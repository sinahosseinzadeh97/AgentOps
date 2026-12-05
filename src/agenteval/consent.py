"""Two permissions that stand before anything leaves this machine, checked in this order.

1. **Consent to the data flow.** A named person allowed one class of data (repository content, or
   evidence) to go to one named provider, and has not taken it back. Recorded, explicit, revocable.
2. **Approval to spend.** Paid calls are off unless `AES_PAID_CALLS_APPROVED=1` is set for the process.
   Consent says where data may go; it says nothing about money.

Both are checked in the service, before a request is built or a trial is queued, and each refusal's code
is the rule that refused. Neither check sends anything.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from agenteval.config import get_settings
from agenteval.experiments import ExperimentError
from agenteval.judge_request import EVIDENCE, REPOSITORY_CONTENT
from agenteval.models import AgentConfig, Consent

DATA_CLASSES = (REPOSITORY_CONTENT, EVIDENCE)
PROVIDER = re.compile(r"^[a-z0-9][a-z0-9.-]{0,62}$")
MAX_NAME, MAX_NOTE = 80, 500


def _person(name: str, what: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= MAX_NAME:
        raise ExperimentError("invalid_request", f"{what} is a name of 1 to {MAX_NAME} characters")
    return name


def live(session: Session, provider: str, data_class: str) -> Consent | None:
    """The consent in force for this provider and class of data, if any."""
    return session.scalars(
        select(Consent).where(
            Consent.provider == provider, Consent.data_class == data_class, Consent.revoked_at.is_(None)
        )
    ).first()


def grant(session: Session, provider: str, data_class: str, granted_by: str, note: str = "") -> Consent:
    """Record that `granted_by` allows `data_class` to be sent to `provider`."""
    if not PROVIDER.match(provider):
        raise ExperimentError("invalid_request", "a provider is named in lowercase letters, digits, . and -")
    if data_class not in DATA_CLASSES:
        raise ExperimentError("invalid_request", f"the class of data is one of {', '.join(DATA_CLASSES)}")
    if len(note) > MAX_NOTE:
        raise ExperimentError("invalid_request", f"a note is at most {MAX_NOTE} characters")
    if live(session, provider, data_class):
        raise ExperimentError("already_granted", f"sending {data_class} to {provider} is already allowed")
    consent = Consent(
        id=uuid.uuid4(), provider=provider, data_class=data_class, granted_by=_person(granted_by, "granted_by"),
        note=note,
    )  # fmt: skip
    session.add(consent)
    session.flush()
    return consent


def revoke(session: Session, consent_id: uuid.UUID, revoked_by: str) -> Consent:
    """Take a consent back. From here on the service refuses what it allowed."""
    revoked_by = _person(revoked_by, "revoked_by")
    changed = session.execute(
        update(Consent)
        .where(Consent.id == consent_id, Consent.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC), revoked_by=revoked_by)
    ).rowcount
    consent = session.get(Consent, consent_id, populate_existing=True)
    if consent is None:
        raise ExperimentError("not_found", f"consent {consent_id} does not exist")
    if not changed:
        raise ExperimentError("already_revoked", "this consent was already revoked")
    return consent


def require(session: Session, provider: str | None, data_classes: Iterable[str], purpose: str) -> None:
    """Refuse unless a live consent covers every class of data `purpose` would send to `provider`."""
    if not provider:
        raise ExperimentError(
            "provider_unknown",
            f"{purpose} would send data to a provider nobody named, so no consent can cover it",
        )
    missing = sorted(name for name in set(data_classes) if live(session, provider, name) is None)
    if missing:
        raise ExperimentError(
            "consent_required",
            f"{purpose} would send {' and '.join(missing)} to {provider}, and nobody has allowed that: "
            "record a consent first",
        )


def require_spend(purpose: str) -> None:
    """Refuse unless paid calls were approved for this process."""
    if not get_settings().paid_calls_approved:
        raise ExperimentError(
            "spend_not_approved",
            f"{purpose} costs money, and paid calls are not approved (AES_PAID_CALLS_APPROVED is not set)",
        )


def can_reach_model(agent: AgentConfig) -> bool:
    """Whatever an agent is labelled: one with a model or a network can send data away and spend money."""
    return agent.kind == "real" or agent.model is not None or agent.needs_network


def clear_agent(session: Session, agent: AgentConfig) -> None:
    """Refuse to run an agent that can reach a model without consent to the data flow and approval to spend."""
    if not can_reach_model(agent):
        return
    purpose = f"running {agent.name}"
    require(session, agent.provider, [REPOSITORY_CONTENT], purpose)
    require_spend(purpose)
