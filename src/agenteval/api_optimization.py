"""HTTP endpoints for instruction bundles and the optimization loop.

Every action answers with the whole session, as `optimization.view` shows it, so the page never has to
guess what an action changed. Nothing here queues a trial except through the service, which checks the
session's limits first; nothing here can run a bundle on held-out tasks, because no endpoint takes one
together with a split. An instruction file is untrusted text: it is stored and returned as text.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from agenteval import optimization
from agenteval.api_shared import ERROR_RESPONSES, Limit, Offset, Page, SessionDep, page
from agenteval.bundles import MAX_BYTES, add_bundle, get_bundle
from agenteval.models import InstructionBundle, OptimizationSession
from agenteval.optimization import Proposer, SessionView

router = APIRouter(responses=ERROR_RESPONSES)
Person = Annotated[str, Field(min_length=1, max_length=80)]
Content = Annotated[
    str, Field(min_length=1, max_length=MAX_BYTES, description=f"At most {MAX_BYTES} bytes of UTF-8 text.")
]


class BundleOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    sha256: str
    size_bytes: int
    created_at: datetime


class BundleDetail(BundleOut):
    content: str = Field(
        description="The instruction file. Untrusted text: show it as text, never as markup."
    )


class BundleCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,79}$")
    content: Content


class SessionCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,59}$")
    agent_config_id: uuid.UUID
    dataset_version_id: uuid.UUID
    baseline_bundle_id: uuid.UUID
    attempts_per_task: int = Field(default=1, ge=1, le=10)
    max_iterations: int = Field(ge=1, le=optimization.MAX_ITERATIONS)
    attempt_budget: int = Field(ge=1, le=1_000_000, description="Trials the session may queue in all.")
    cost_budget_usd: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=14,
        decimal_places=6,
        description="Required for an agent that calls a model.",
    )
    created_by: Person


class SessionSummary(BaseModel):
    id: uuid.UUID
    name: str
    agent_name: str
    agent_kind: str
    simulated: bool = Field(
        description="True unless the agent calls a model. Never evidence about a real agent."
    )
    dataset_name: str
    dataset_version: int
    champion_seq: int
    candidates: int
    created_at: datetime


class CandidateCreate(BaseModel):
    content: Content
    proposed_by: Person
    note: str = Field(default="", max_length=optimization.MAX_TEXT)
    proposer: str = Field(default=optimization.HUMAN, max_length=40)


class ByPerson(BaseModel):
    by: Person


class Refusal(ByPerson):
    reason: str = Field(min_length=1, max_length=optimization.MAX_TEXT)


class Rollback(Refusal):
    to_candidate_id: uuid.UUID


def _detail(bundle: InstructionBundle) -> BundleDetail:
    return BundleDetail.model_validate(bundle, from_attributes=True)


def _summary(owner: OptimizationSession) -> SessionSummary:
    agent, dataset = owner.agent_config, owner.dataset_version
    return SessionSummary(
        id=owner.id, name=owner.name, agent_name=agent.name, agent_kind=agent.kind, simulated=agent.kind != "real",
        dataset_name=dataset.name, dataset_version=dataset.version,
        champion_seq=next(c.seq for c in owner.candidates if c.id == owner.champion_candidate_id),
        candidates=len(owner.candidates), created_at=owner.created_at,
    )  # fmt: skip


@router.get("/bundles", tags=["optimization"])
def list_bundles(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[BundleOut]:
    """Recorded instruction bundles, newest first, without their text."""
    statement = select(InstructionBundle).order_by(
        InstructionBundle.created_at.desc(), InstructionBundle.name, InstructionBundle.version.desc()
    )
    return page(
        session, statement, limit, offset, lambda b: BundleOut.model_validate(b, from_attributes=True)
    )


@router.post("/bundles", status_code=201, tags=["optimization"])
def post_bundle(body: BundleCreate, session: SessionDep) -> BundleDetail:
    """Record an instruction file. Unchanged content keeps its version; changed content is the next one."""
    return _detail(add_bundle(session, body.name, body.content))


@router.get("/bundles/{bundle_id}", tags=["optimization"])
def read_bundle(bundle_id: uuid.UUID, session: SessionDep) -> BundleDetail:
    return _detail(get_bundle(session, bundle_id))


@router.get("/optimization/proposers", tags=["optimization"])
def list_proposers() -> list[Proposer]:
    """Where a candidate's file can come from. A model-backed proposer is registered and not available."""
    return list(optimization.PROPOSERS)


@router.get("/optimization/sessions", tags=["optimization"])
def list_sessions(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[SessionSummary]:
    statement = select(OptimizationSession).order_by(
        OptimizationSession.created_at.desc(), OptimizationSession.name
    )
    return page(session, statement, limit, offset, _summary)


@router.post("/optimization/sessions", status_code=201, tags=["optimization"])
def post_session(body: SessionCreate, session: SessionDep) -> SessionView:
    """Open a session and queue its baseline's development trials, if they fit its own limits."""
    owner = optimization.start_session(session, **body.model_dump())
    return optimization.view(session, owner.id)


@router.get("/optimization/sessions/{session_id}", tags=["optimization"])
def read_session(session_id: uuid.UUID, session: SessionDep) -> SessionView:
    """A session: its limits and what is used, its candidates in order with each decision, the champion
    history, the ledger, and every held-out evaluation with its number. Held-out results appear only for
    a candidate the gate accepted, once every one of its held-out trials has ended."""
    return optimization.view(session, session_id)


@router.post("/optimization/sessions/{session_id}/candidates", status_code=201, tags=["optimization"])
def post_candidate(session_id: uuid.UUID, body: CandidateCreate, session: SessionDep) -> SessionView:
    """Put an instruction file forward. Nothing runs until a person approves it and it is evaluated."""
    optimization.propose(
        session, session_id, content=body.content, proposed_by=body.proposed_by, note=body.note,
        proposer=body.proposer,
    )  # fmt: skip
    return optimization.view(session, session_id)


@router.post("/optimization/candidates/{candidate_id}/approve", tags=["optimization"])
def post_approve(candidate_id: uuid.UUID, body: ByPerson, session: SessionDep) -> SessionView:
    """A person lets the candidate be evaluated."""
    candidate = optimization.approve(session, candidate_id, body.by)
    return optimization.view(session, candidate.session_id)


@router.post("/optimization/candidates/{candidate_id}/reject", tags=["optimization"])
def post_reject(candidate_id: uuid.UUID, body: Refusal, session: SessionDep) -> SessionView:
    """A person turns the candidate down before it is evaluated. It stays readable, with the reason."""
    candidate = optimization.reject(session, candidate_id, body.by, body.reason)
    return optimization.view(session, candidate.session_id)


@router.post("/optimization/candidates/{candidate_id}/evaluate", status_code=202, tags=["optimization"])
def post_evaluate(candidate_id: uuid.UUID, session: SessionDep) -> SessionView:
    """Queue the candidate's development trials. Refused, with the limit's code, when a limit is reached."""
    candidate = optimization.evaluate(session, candidate_id)
    return optimization.view(session, candidate.session_id)


@router.post("/optimization/candidates/{candidate_id}/decide", tags=["optimization"])
def post_decide(candidate_id: uuid.UUID, session: SessionDep) -> SessionView:
    """Put the candidate to the gate once its development trials have ended. It takes no parameter:
    the same recorded results always give the same decision."""
    candidate = optimization.decide(session, candidate_id)
    return optimization.view(session, candidate.session_id)


@router.post("/optimization/sessions/{session_id}/rollback", tags=["optimization"])
def post_rollback(session_id: uuid.UUID, body: Rollback, session: SessionDep) -> SessionView:
    """Restore an earlier champion. The champions after it become rolled back; the history is kept."""
    optimization.rollback(session, session_id, body.to_candidate_id, body.by, body.reason)
    return optimization.view(session, session_id)
