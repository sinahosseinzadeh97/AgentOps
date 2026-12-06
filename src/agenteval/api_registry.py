"""HTTP endpoints for the agent registry, consent, the audit log, settings and onboarding.

A credential appears here only as the name of the environment variable that holds it. No endpoint
reads such a variable, so none can return its value.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agenteval import __version__, consent, judges
from agenteval.agents import VERSION_PATTERN, register_agent
from agenteval.api_shared import ERROR_RESPONSES, AgentOut, Limit, Offset, Page, SessionDep, agent_out, page
from agenteval.config import get_settings
from agenteval.metrics import GRADED_STATE
from agenteval.models import (
    AgentConfig,
    Attempt,
    AuditEntry,
    Consent,
    DatasetVersion,
    JudgeAssessment,
    PolicyVersion,
    Run,
)

router = APIRouter(responses=ERROR_RESPONSES)
Person = Annotated[str, Field(min_length=1, max_length=80)]
DataClass = Literal["repository-content", "evidence"]


class AgentRegistryOut(AgentOut):
    config_hash: str = Field(
        description="A hash of how the agent runs: its Harbor agent, model, arguments, network."
    )
    needs_network: bool
    provider: str | None = Field(
        description="Who the agent sends data to. Null for an agent that calls no model."
    )
    credential_env: str | None = Field(
        description="The name of a variable. A credential's value is never stored."
    )
    registered_by: str
    trials_finished: int = Field(
        description="Graded trials of this agent recorded here: what was actually run."
    )
    created_at: datetime


class AgentCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,59}$")
    harbor_agent: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,39}$", description="One of Harbor's own agents, by name."
    )
    model: str = Field(min_length=1, max_length=120)
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    credential_env: str = Field(
        pattern=r"^[A-Z][A-Z0-9_]{0,63}$", description="The NAME of the variable that holds the credential."
    )
    registered_by: Person
    version: str | None = Field(
        default=None,
        pattern=f"^{VERSION_PATTERN}$",
        description="The release of the agent's tool to install in every trial, such as 0.174.0. "
        "Left out, nothing is pinned.",
    )


class ConsentOut(BaseModel):
    id: uuid.UUID
    provider: str
    data_class: str
    granted_by: str
    note: str
    granted_at: datetime
    revoked_by: str | None
    revoked_at: datetime | None
    live: bool = Field(description="True until it is revoked.")


class ConsentCreate(BaseModel):
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    data_class: DataClass
    granted_by: Person
    note: str = Field(default="", max_length=consent.MAX_NOTE)


class ConsentRevoke(BaseModel):
    revoked_by: Person


class AuditOut(BaseModel):
    id: int
    at: datetime
    actor: str
    action: str
    subject: str
    detail: dict[str, Any]


class CredentialRef(BaseModel):
    used_by: str
    kind: str = Field(description="agent or judge.")
    provider: str | None
    env: str = Field(description="The variable's name. Its value is not read by the API and is never shown.")


class SettingsOut(BaseModel):
    version: str
    paid_calls_approved: bool = Field(
        description="False unless AES_PAID_CALLS_APPROVED=1: nothing paid starts."
    )
    allowed_hosts: list[str]
    cors_origins: list[str]
    worker_concurrency: int
    harbor_installed: bool
    providers: list[str] = Field(description="Every provider a registered agent or judge would send data to.")
    data_classes: list[str]
    credentials: list[CredentialRef]


class Step(BaseModel):
    id: str
    title: str
    done: bool
    detail: str
    how: str = Field(description="The command or the page that completes this step.")


class OnboardingOut(BaseModel):
    steps: list[Step]


def _consent_out(row: Consent) -> ConsentOut:
    return ConsentOut(
        id=row.id, provider=row.provider, data_class=row.data_class, granted_by=row.granted_by, note=row.note,
        granted_at=row.granted_at, revoked_by=row.revoked_by, revoked_at=row.revoked_at,
        live=row.revoked_at is None,
    )  # fmt: skip


def _registry_out(agent: AgentConfig, finished: int) -> AgentRegistryOut:
    return AgentRegistryOut(
        **agent_out(agent).model_dump(), config_hash=agent.config_hash, needs_network=agent.needs_network,
        provider=agent.provider, credential_env=agent.credential_env, registered_by=agent.registered_by,
        trials_finished=finished, created_at=agent.created_at,
    )  # fmt: skip


def _finished(session: Session) -> dict[uuid.UUID, int]:
    counted = (
        select(Run.agent_config_id, func.count())
        .join(Attempt, Attempt.run_id == Run.id)
        .where(Attempt.state == GRADED_STATE)
        .group_by(Run.agent_config_id)
    )
    return {agent_id: count for agent_id, count in session.execute(counted)}


@router.get("/agents/registry", tags=["agents"])
def read_registry(session: SessionDep) -> list[AgentRegistryOut]:
    """Every agent with its kind, its configuration hash, and how many graded trials it has here."""
    finished = _finished(session)
    agents = session.scalars(select(AgentConfig).order_by(AgentConfig.name)).all()
    return [_registry_out(agent, finished.get(agent.id, 0)) for agent in agents]


@router.post("/agents", status_code=201, tags=["agents"])
def post_agent(body: AgentCreate, session: SessionDep) -> AgentRegistryOut:
    """Record a model-backed agent as unverified. Nothing runs, and no credential is taken: only its name."""
    return _registry_out(register_agent(session, **body.model_dump()), 0)


@router.get("/consents", tags=["consent"])
def list_consents(session: SessionDep) -> list[ConsentOut]:
    """Every consent ever granted, newest first, with whether it is still in force."""
    rows = session.scalars(select(Consent).order_by(Consent.granted_at.desc(), Consent.id)).all()
    return [_consent_out(row) for row in rows]


@router.post("/consents", status_code=201, tags=["consent"])
def post_consent(body: ConsentCreate, session: SessionDep) -> ConsentOut:
    """Allow one class of data to be sent to one named provider. Nothing is sent by granting."""
    return _consent_out(consent.grant(session, body.provider, body.data_class, body.granted_by, body.note))


@router.post("/consents/{consent_id}/revoke", tags=["consent"])
def post_revoke(consent_id: uuid.UUID, body: ConsentRevoke, session: SessionDep) -> ConsentOut:
    """Take a consent back. From here on, whatever it allowed is refused."""
    return _consent_out(consent.revoke(session, consent_id, body.revoked_by))


@router.get("/audit", tags=["audit"])
def list_audit(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0, action: str | None = None
) -> Page[AuditOut]:
    """What people decided, newest first: overrides, consents granted and revoked, agents registered."""
    statement = select(AuditEntry).order_by(AuditEntry.id.desc())
    if action:
        statement = statement.where(AuditEntry.action == action)
    return page(
        session, statement, limit, offset, lambda row: AuditOut.model_validate(row, from_attributes=True)
    )


@router.get("/settings", tags=["status"])
def read_settings(session: SessionDep) -> SettingsOut:
    """How this installation is set up. Credentials are listed by variable name only."""
    settings = get_settings()
    agents = session.scalars(
        select(AgentConfig).where(AgentConfig.credential_env.is_not(None)).order_by(AgentConfig.name)
    ).all()
    credentials = [
        CredentialRef(
            used_by=agent.name, kind="agent", provider=agent.provider, env=agent.credential_env or ""
        )
        for agent in agents
    ] + [
        CredentialRef(used_by=judge.name, kind="judge", provider=judge.provider, env=judge.credential_env)
        for judge in judges.REGISTRY.values()
        if judge.credential_env
    ]
    named = session.scalars(select(AgentConfig.provider).where(AgentConfig.provider.is_not(None))).all()
    providers = {*named, *(judge.provider for judge in judges.REGISTRY.values() if judge.provider)}
    return SettingsOut(
        version=__version__, paid_calls_approved=settings.paid_calls_approved,
        allowed_hosts=list(settings.allowed_hosts), cors_origins=list(settings.cors_origins),
        worker_concurrency=settings.worker_concurrency, harbor_installed=settings.harbor_bin.is_file(),
        providers=sorted(providers), data_classes=list(consent.DATA_CLASSES), credentials=credentials,
    )  # fmt: skip


def _count(session: Session, statement: Any) -> int:
    return session.scalar(select(func.count()).select_from(statement.subquery())) or 0


@router.get("/onboarding", tags=["status"])
def read_onboarding(session: SessionDep) -> OnboardingOut:
    """What a fresh installation still needs before it shows a result, each step with how to do it."""
    agents = _count(session, select(AgentConfig.id))
    frozen = _count(session, select(DatasetVersion.id).where(DatasetVersion.state == "frozen"))
    graded = _count(session, select(Attempt.id).where(Attempt.state == GRADED_STATE))
    policies = _count(session, select(PolicyVersion.id))
    judged = _count(session, select(JudgeAssessment.id))
    steps = [
        Step(id="agents", title="Record the built-in agents", done=agents > 0,
             detail=f"{agents} agent configuration(s) recorded.", how="uv run aes seed"),
        Step(id="dataset", title="Freeze a dataset", done=frozen > 0,
             detail=f"{frozen} frozen dataset version(s).",
             how="uv run aes tasks validate demo --all && uv run aes dataset import demo/tasks demo && "
                 "uv run aes dataset freeze demo"),
        Step(id="experiment", title="Run an experiment", done=graded > 0,
             detail=f"{graded} graded attempt(s).",
             how="Create and start one on the Experiments page, with `make worker` running."),
        Step(id="policy", title="Record an architecture policy", done=policies > 0,
             detail=f"{policies} policy version(s).", how="uv run aes policy add demo/policies/ledgerly.toml"),
        Step(id="judges", title="Judge an attempt", done=judged > 0,
             detail=f"{judged} assessment(s). Only simulated judges can be asked today.",
             how="Open a graded attempt, then its Judges tab."),
    ]  # fmt: skip
    return OnboardingOut(steps=steps)
