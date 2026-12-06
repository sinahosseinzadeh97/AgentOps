"""Two permissions that stand before anything leaves this machine, checked in this order.

1. **Consent to the data flow.** A named person allowed one class of data (repository content, or
   evidence) to go to one named provider, and has not taken it back. Recorded, explicit, revocable.
2. **Approval to spend, up to an amount.** Paid calls are off unless `AES_PAID_CALLS_APPROVED=1` and
   `AES_PAID_CALLS_CAP_USD` are set for the process. Consent says where data may go; it says nothing
   about money. A paid trial is not launched once what earlier ones recorded would pass the amount, or
   once one of them left its cost unknown (ADR 0015).

All are checked in the service, before a request is built or a trial is queued, and again by the worker
before each launch. Each refusal's code is the rule that refused. No check sends anything.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from agenteval.config import get_settings
from agenteval.experiments import ExperimentError
from agenteval.judge_request import EVIDENCE, REPOSITORY_CONTENT
from agenteval.models import AgentConfig, Attempt, Consent, Run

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


def require_spend(purpose: str) -> Decimal:
    """Refuse unless paid calls were approved for this process, up to an amount. Returns the amount."""
    settings = get_settings()
    if not settings.paid_calls_approved:
        raise ExperimentError(
            "spend_not_approved",
            f"{purpose} costs money, and paid calls are not approved (AES_PAID_CALLS_APPROVED is not set)",
        )
    if settings.paid_calls_cap_usd is None:
        raise ExperimentError(
            "spend_cap_required",
            f"{purpose} costs money, and the approval names no amount (AES_PAID_CALLS_CAP_USD is not a "
            "positive number of dollars)",
        )
    return settings.paid_calls_cap_usd


def can_reach_model(agent: AgentConfig) -> bool:
    """Whatever an agent is labelled: one with a model or a network can send data away and spend money."""
    return agent.kind == "real" or agent.model is not None or agent.needs_network


_REACHES_MODEL = or_(
    AgentConfig.kind == "real", AgentConfig.model.is_not(None), AgentConfig.needs_network
)  # the same rule, in SQL
ENDED = ("finished", "infra_failed", "cancelled")


def require_within_cap(session: Session, purpose: str, cap: Decimal) -> None:
    """Refuse a paid trial once what earlier ones recorded would pass the approved amount, or is unknown.

    It counts every trial of an agent that can reach a model, in every experiment: the amount is what
    this installation may spend. A trial spent something if it was launched (it then has a network mode).
    One that ended without a recorded cost, or with a cost of zero, or was tried more than once (only the
    last try's cost is kept), leaves the total unknown, and an unknown total is not under any amount.
    The check runs before each launch, so it needs the trial before to have ended: one worker slot
    (AES_WORKER_CONCURRENCY=1). It cannot stop a trial that is running, and the first trial has nothing
    to be projected from: the provider's own spend limit on the key is the ceiling, not this.
    """
    trials = session.execute(
        select(Attempt.state, Attempt.cost_usd, Attempt.try_no, Attempt.network_enforcement)
        .join(Run, Run.id == Attempt.run_id)
        .join(AgentConfig, AgentConfig.id == Run.agent_config_id)
        .where(_REACHES_MODEL, or_(Attempt.network_enforcement.is_not(None), Attempt.try_no > 0))
    ).all()
    ended = [cost for state, cost, _, launched in trials if launched and state in ENDED]
    unknown = sum(
        1
        for state, cost, tries, launched in trials
        if tries > 0 or (launched and state in ENDED and not cost)  # no cost, or a cost of zero
    )
    if unknown:
        raise ExperimentError(
            "cost_unverifiable",
            f"{unknown} paid trial{'' if unknown == 1 else 's'} ended without a recorded cost or was tried "
            f"more than once, so nobody can show that the approved ${cap:.2f} holds: a cost that was not "
            "recorded is unknown, not zero",
        )
    spent = sum(ended, Decimal(0))
    running = sum(1 for state, *_ in trials if state == "running")
    projected = spent + (spent / len(ended)) * (running + 1) if ended else spent
    if spent >= cap or projected > cap:
        raise ExperimentError(
            "spend_cap_reached",
            f"{purpose} is not started: ${spent:.2f} is recorded as spent, and one more trial at the mean "
            f"recorded cost would bring it to about ${projected:.2f}, against the approved ${cap:.2f}",
        )


def clear_agent(session: Session, agent: AgentConfig) -> None:
    """Refuse to run an agent that can reach a model without consent to the data flow and approval to spend."""
    if not can_reach_model(agent):
        return
    purpose = f"running {agent.name}"
    require(session, agent.provider, [REPOSITORY_CONTENT], purpose)
    require_within_cap(session, purpose, require_spend(purpose))
