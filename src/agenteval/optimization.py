"""The optimization loop: a session tries candidate instruction bundles against its champion.

A session belongs to one agent and one frozen dataset version. Its baseline bundle is the first champion.
A candidate is a file a person supplies; a person approves it before any trial is spent; its development
trials are queued only if the session's limits allow; the gate (gate.py) then accepts it, rejects it or
finds it inconclusive, and the decision is stored with what it rests on.

**The held-out split is sealed.** Everything above reads development tasks only. Held-out tasks run once,
for a candidate the gate accepted, and each such run is numbered: a second look is no longer independent
of the choices made after the first. The database refuses any other way in (migration 0004).

**The ledger** is append-only. `reserved` is trials queued, `settled` is what they turned out to cost.
A cost that was not recorded is unavailable, never zero: under a cost budget, one ended trial without a
recorded cost means nobody can show the budget holds, so nothing more is queued. A session for a real
agent must have a cost budget. The budget is checked between experiments and cannot stop one midway.

Every function that changes something locks the session row first, so two requests take turns.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from pydantic import TypeAdapter
from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from agenteval import gate, metrics, stats
from agenteval.agents import takes_instructions
from agenteval.bundles import add_bundle, encode, get_bundle
from agenteval.experiments import DEVELOPMENT, HELD_OUT, ExperimentError, lay_out, start_experiment
from agenteval.guardian import policies_for
from agenteval.models import (
    AgentConfig,
    Attempt,
    ChampionChange,
    DatasetVersion,
    Experiment,
    HoldoutEvaluation,
    LedgerEntry,
    OptimizationCandidate,
    OptimizationSession,
    PolicyEvaluation,
    Run,
)
from agenteval.states import InvalidTransition, transition

BASELINE, HUMAN = "baseline", "human"
RESERVED, SETTLED = "reserved", "settled"
LIVE_ATTEMPTS = ("pending", "running")
MAX_ITERATIONS = 1000
MAX_ATTEMPT_BUDGET = 1_000_000
MAX_COST_BUDGET = Decimal(10) ** 8  # what the column holds; a budget is below it
MAX_TEXT = 2000
SEALED = "held-out tasks run once, and only for a candidate the gate accepted"
SIMULATED_CAVEAT = (
    "This session runs a reference or simulated agent, which calls no model and does what its instruction "
    "file names. It shows that the loop works; it is no evidence about any real agent."
)
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,59}")
_ORDINALS = {2: "second", 3: "third", 4: "fourth", 5: "fifth"}


@dataclass(frozen=True)
class Proposer:
    """Where a candidate's file can come from. Only an available proposer may supply one."""

    name: str
    kind: str
    verification: str
    available: bool
    description: str


class CandidateProposer(Protocol):
    """What a model-backed proposer would implement. Nothing here does, and nothing calls it."""

    def propose(self, champion: str, failures: Sequence[str]) -> str:
        """The next instruction file, given the champion's and what its attempts fell short on."""
        ...


PROPOSERS = (
    Proposer(
        HUMAN,
        "human",
        "verified",
        True,
        "A person writes the instruction file and supplies it through the API or the command line.",
    ),
    Proposer(
        "model",
        "model",
        "unverified",
        False,
        "A model would read the champion's failures and write the next file. An interface only: it has "
        "never run here, and using it is a paid call that sends repository content to a provider, which "
        "nobody has approved.",
    ),
)


# --- what a session shows -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Admission:
    """Whether trials may be queued now. `code` names the limit that refuses, and is the error's code."""

    allowed: bool
    code: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Limits:
    max_iterations: int
    iterations_used: int
    attempt_budget: int
    attempts_used: int
    cost_budget_usd: Decimal | None  # None: this session has no cost budget
    cost_usd: Decimal | None  # recorded cost of ended trials; None when none recorded one: never zero
    cost_unrecorded: int  # ended trials that recorded no cost
    next_evaluation: Admission  # whether one more candidate's development trials could be queued


@dataclass(frozen=True)
class BundleRef:
    id: uuid.UUID
    name: str
    version: int
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class Development:
    """A candidate's solved rate on the development tasks. The rate is over decided attempts."""

    experiment_id: uuid.UUID
    state: str
    attempts: int
    met: int
    decided: int
    rate: float | None


@dataclass(frozen=True)
class Holdout:
    """A candidate's held-out evaluation: sealed, not run (with why), running, or available.

    Numbers appear only once every trial has ended. `look` is the evaluation's number within the session,
    `dataset_look` its number among all sessions on the dataset version, which is what its worth depends on.
    """

    status: str
    reason: str | None = None
    look: int | None = None
    dataset_look: int | None = None  # its number among every session's looks at this dataset version
    experiment_id: uuid.UUID | None = None
    attempts: int | None = None
    met: int | None = None
    decided: int | None = None
    rate: stats.Estimate | None = None
    note: str | None = None


@dataclass(frozen=True)
class HoldoutPlan:
    """Whether an accepted candidate's held-out trials were queued, and which limit refused if not."""

    queued: bool
    code: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class DecisionRecord:
    """A candidate's stored decision as it is shown: the gate's, a person's refusal, or a baseline's.

    Only `verdict` and `reasons` are always there; the rest is what the gate recorded (gate.Decision).
    """

    verdict: str
    reasons: list[str]
    by: str | None = None  # the person, when a person turned the candidate down
    criteria: list[gate.Criterion] = field(default_factory=list)
    regressions: list[gate.Regression] = field(default_factory=list)
    unavailable: list[gate.Unavailable] = field(default_factory=list)
    tasks: list[gate.TaskRow] = field(default_factory=list)
    champion_rate: float | None = None
    candidate_rate: float | None = None
    difference: float | None = None
    test: stats.Significance | None = None
    alpha: float | None = None
    seed: int | None = None
    simulated: bool | None = None
    caveats: list[str] = field(default_factory=list)
    holdout: HoldoutPlan | None = None


_DECISION = TypeAdapter(DecisionRecord)


@dataclass(frozen=True)
class CandidateView:
    id: uuid.UUID
    seq: int
    source: str
    state: str
    note: str
    proposed_by: str
    approved_by: str | None
    approved_at: datetime | None
    bundle: BundleRef
    is_champion: bool
    parent_seq: int | None
    development: Development | None
    decision: DecisionRecord | None
    decided_at: datetime | None
    holdout: Holdout
    created_at: datetime


@dataclass(frozen=True)
class LedgerRow:
    id: int
    kind: str
    purpose: str
    candidate_seq: int
    experiment_id: uuid.UUID
    attempts: int
    cost_usd: Decimal | None
    unrecorded: int | None
    created_at: datetime


@dataclass(frozen=True)
class ChampionRow:
    candidate_seq: int
    cause: str
    actor: str
    reason: str
    at: datetime


@dataclass(frozen=True)
class SessionView:
    id: uuid.UUID
    name: str
    agent_name: str
    agent_kind: str
    simulated: bool
    caveat: str
    dataset_version_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    development_tasks: int
    held_out_tasks: int
    attempts_per_task: int
    limits: Limits
    champion_seq: int
    candidates: list[CandidateView]
    champion_history: list[ChampionRow]
    ledger: list[LedgerRow]
    holdout_looks: int  # held-out evaluations of this session
    holdout_looks_on_dataset: int  # and of every session on this dataset version
    created_by: str
    created_at: datetime


# --- small helpers --------------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _refuse(code: str, message: str) -> ExperimentError:
    return ExperimentError(code, message)


def _text(value: str, what: str, limit: int = MAX_TEXT) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit:
        raise _refuse("invalid_request", f"{what} must be between 1 and {limit} characters")
    return cleaned


def _person(value: str) -> str:
    return _text(value, "the name of the person", 80)


def _lock(session: Session, session_id: uuid.UUID) -> OptimizationSession:
    """The session row, locked until the transaction ends: every change to a session takes its turn here."""
    found = session.execute(
        select(OptimizationSession)
        .where(OptimizationSession.id == session_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if found is None:
        raise _refuse("not_found", f"optimization session {session_id} does not exist")
    return found


def _for_change(
    session: Session, candidate_id: uuid.UUID
) -> tuple[OptimizationSession, OptimizationCandidate]:
    candidate = session.get(OptimizationCandidate, candidate_id)
    if candidate is None:
        raise _refuse("not_found", f"candidate {candidate_id} does not exist")
    owner = _lock(session, candidate.session_id)
    session.refresh(candidate)  # its state as of the lock
    return owner, candidate


def _done(session: Session, owner: OptimizationSession, *rows: object) -> None:
    """Write what changed and forget what was loaded before it, so the caller reads the new state."""
    session.flush()
    for row in (owner, *rows):
        session.expire(row)


def _split_size(dataset: DatasetVersion, split: str) -> int:
    return sum(member.split == split for member in dataset.members)


# --- the ledger and the limits ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Usage:
    iterations: int
    attempts: int  # trials queued
    ran: int  # trials that ran, in experiments that have ended
    cost_usd: Decimal | None
    unrecorded: int
    live: int  # experiments whose trials have not all ended
    undecided: int | None  # the number of a candidate whose trials were queued and that the gate has not seen


def _is_live(session: Session, experiment_id: uuid.UUID | None) -> bool:
    live = (
        select(Attempt.id)
        .join(Run)
        .where(Run.experiment_id == experiment_id, Attempt.state.in_(LIVE_ATTEMPTS))
    )
    return bool(session.scalar(select(exists(live))))


def _settle(session: Session, owner: OptimizationSession) -> None:
    """Enter every experiment of the session whose trials have all ended, once, with what they recorded.

    A trial ran if it was ever started. What it recorded is summed, and a total with nothing recorded is
    NULL, not 0. A trial counts as unrecorded when it recorded no cost, and also when it was tried more
    than once: only the last try's cost is kept, so what the earlier tries spent is unknown.
    """
    entries = session.scalars(select(LedgerEntry).where(LedgerEntry.session_id == owner.id)).all()
    settled = {entry.experiment_id for entry in entries if entry.kind == SETTLED}
    for entry in entries:
        if entry.kind != RESERVED or entry.experiment_id in settled or _is_live(session, entry.experiment_id):
            continue
        ran = session.execute(
            select(Attempt.cost_usd, Attempt.try_no)
            .join(Run)
            .where(Run.experiment_id == entry.experiment_id, Attempt.started_at.is_not(None))
        ).all()
        recorded = [cost for cost, _ in ran if cost is not None and cost >= 0]
        known = sum(1 for cost, tries in ran if cost is not None and cost >= 0 and tries == 0)
        session.execute(
            insert(LedgerEntry)
            .values(
                session_id=owner.id,
                candidate_id=entry.candidate_id,
                experiment_id=entry.experiment_id,
                kind=SETTLED,
                purpose=entry.purpose,
                attempts=len(ran),
                cost_usd=sum(recorded, Decimal(0)) if recorded else None,
                unrecorded=len(ran) - known,
            )
            .on_conflict_do_nothing()
        )
    session.expire(owner, ["ledger"])


def _usage(session: Session, owner: OptimizationSession) -> _Usage:
    sums = {
        kind: (count, attempts or 0, cost, unrecorded or 0)
        for kind, count, attempts, cost, unrecorded in session.execute(
            select(
                LedgerEntry.kind,
                func.count(),
                func.sum(LedgerEntry.attempts),
                func.sum(LedgerEntry.cost_usd),
                func.sum(LedgerEntry.unrecorded),
            )
            .where(LedgerEntry.session_id == owner.id)
            .group_by(LedgerEntry.kind)
        )
    }
    reserved, settled = sums.get(RESERVED, (0, 0, None, 0)), sums.get(SETTLED, (0, 0, None, 0))
    iterations = session.scalar(
        select(func.count())
        .select_from(OptimizationCandidate)
        .where(
            OptimizationCandidate.session_id == owner.id,
            OptimizationCandidate.seq > 0,
            OptimizationCandidate.dev_experiment_id.is_not(None),
        )
    )
    undecided = session.scalar(
        select(func.min(OptimizationCandidate.seq)).where(
            OptimizationCandidate.session_id == owner.id, OptimizationCandidate.state == "evaluating"
        )
    )
    return _Usage(
        iterations=iterations or 0,
        attempts=reserved[1],
        ran=settled[1],
        cost_usd=settled[2],
        unrecorded=settled[3],
        live=reserved[0] - settled[0],
        undecided=undecided,
    )


def _admission(owner: OptimizationSession, usage: _Usage, attempts: int, *, iteration: bool) -> Admission:
    """Whether `attempts` more trials may be queued. Checked before every queueing, in this order."""
    if usage.live:
        return Admission(False, "session_busy", "trials this session queued earlier have not ended yet")
    if iteration and usage.undecided is not None:
        # Were another candidate's trials queued now, this one could be accepted while they run, and its
        # one held-out evaluation would be refused as busy and never happen.
        reason = f"candidate {usage.undecided} has not been put to the gate yet: decide it first"
        return Admission(False, "undecided_candidate", reason)
    if iteration and usage.iterations >= owner.max_iterations:
        return Admission(
            False, "iteration_limit", f"all {owner.max_iterations} iterations of this session are used"
        )
    if usage.attempts + attempts > owner.attempt_budget:
        reason = (
            f"{attempts} more trials on top of the {usage.attempts} already queued would pass the attempt "
            f"budget of {owner.attempt_budget}"
        )
        return Admission(False, "attempt_budget_exhausted", reason)
    budget = owner.cost_budget_usd
    if budget is None:
        return Admission(True)
    if usage.unrecorded:
        reason = (
            f"{usage.unrecorded} trial{'' if usage.unrecorded == 1 else 's'} ended without a recorded cost, "
            "so nobody can show that the cost "
            f"budget of ${budget:.2f} holds: a cost that was not recorded is unknown, not zero"
        )
        return Admission(False, "cost_unverifiable", reason)
    spent = usage.cost_usd or Decimal(0)  # nothing has run yet, or every trial that ran recorded its cost
    if spent >= budget:
        reason = f"${spent:.2f} is recorded as spent, which reaches the cost budget of ${budget:.2f}"
        return Admission(False, "cost_budget_exhausted", reason)
    if usage.ran:
        mean = spent / usage.ran
        projected = spent + mean * attempts
        if projected > budget:
            reason = (
                f"{attempts} more trials at the mean recorded cost of ${mean:.4f} each would bring the "
                f"recorded ${spent:.2f} to about ${projected:.2f}, over the cost budget of ${budget:.2f}"
            )
            return Admission(False, "cost_budget_exhausted", reason)
    return Admission(True)


def _queue(
    session: Session, owner: OptimizationSession, candidate: OptimizationCandidate, split: str, purpose: str
) -> Experiment:
    """Lay out an experiment for a candidate on one split and enter it in the ledger. The caller starts it."""
    suffix = "dev" if split == DEVELOPMENT else "holdout"
    experiment = lay_out(
        session,
        f"opt.{owner.name}.c{candidate.seq}.{suffix}",
        owner.dataset_version,
        [owner.agent_config],
        owner.attempts_per_task,
        split,
        candidate.bundle,
    )
    session.add(
        LedgerEntry(
            session_id=owner.id,
            candidate_id=candidate.id,
            experiment_id=experiment.id,
            kind=RESERVED,
            purpose=purpose,
            attempts=_split_size(owner.dataset_version, split) * owner.attempts_per_task,
        )
    )
    return experiment


def _admit(session: Session, owner: OptimizationSession, split: str, *, iteration: bool) -> Admission:
    _settle(session, owner)
    attempts = _split_size(owner.dataset_version, split) * owner.attempts_per_task
    return _admission(owner, _usage(session, owner), attempts, iteration=iteration)


def _crown(
    session: Session, owner: OptimizationSession, was: uuid.UUID | None, now: uuid.UUID, cause: str, actor: str,
    reason: str,
) -> None:  # fmt: skip
    """Move the champion, if it is still the one the caller saw, and append the change to the history."""
    moved = session.execute(
        update(OptimizationSession)
        .where(
            OptimizationSession.id == owner.id,
            OptimizationSession.champion_candidate_id.is_not_distinct_from(was),
        )
        .values(champion_candidate_id=now)
    ).rowcount
    if moved != 1:
        raise InvalidTransition(f"the champion of session {owner.name} changed meanwhile")
    session.add(
        ChampionChange(session_id=owner.id, candidate_id=now, cause=cause, actor=actor, reason=reason)
    )


def find_session(session: Session, name: str) -> OptimizationSession:
    found = session.scalars(select(OptimizationSession).where(OptimizationSession.name == name)).first()
    if found is None:
        raise _refuse("not_found", f"no optimization session is named {name!r}")
    return found


def find_candidate(session: Session, name: str, seq: int) -> OptimizationCandidate:
    """A candidate by its session's name and its number, which is how the command line names one."""
    owner = find_session(session, name)
    found = session.scalars(
        select(OptimizationCandidate).where(
            OptimizationCandidate.session_id == owner.id, OptimizationCandidate.seq == seq
        )
    ).first()
    if found is None:
        raise _refuse("not_found", f"session {name} has no candidate {seq}")
    return found


# --- the loop -----------------------------------------------------------------------------------------------


def start_session(
    session: Session,
    *,
    name: str,
    agent_config_id: uuid.UUID,
    dataset_version_id: uuid.UUID,
    baseline_bundle_id: uuid.UUID,
    max_iterations: int,
    attempt_budget: int,
    created_by: str,
    attempts_per_task: int = 1,
    cost_budget_usd: Decimal | None = None,
) -> OptimizationSession:
    """Open a session and queue its baseline's development trials. Refused if they would pass a limit."""
    if not _NAME.fullmatch(name):
        raise _refuse(
            "invalid_request",
            "a session name is 1 to 60 of a-z, 0-9, dot, dash and underscore, starting with a letter or digit",
        )
    person = _person(created_by)
    if (
        not 1 <= max_iterations <= MAX_ITERATIONS
        or not 1 <= attempt_budget <= MAX_ATTEMPT_BUDGET
        or not 1 <= attempts_per_task <= 10
        or (
            cost_budget_usd is not None
            and not (cost_budget_usd.is_finite() and 0 < cost_budget_usd < MAX_COST_BUDGET)
        )
    ):
        raise _refuse(
            "invalid_limit",
            f"iterations are 1 to {MAX_ITERATIONS}, attempts per task 1 to 10, the attempt budget 1 to "
            f"{MAX_ATTEMPT_BUDGET}, and a cost budget, when given, above zero and below {MAX_COST_BUDGET:f}",
        )
    agent = session.get(AgentConfig, agent_config_id)
    if agent is None:
        raise _refuse("not_found", f"agent configuration {agent_config_id} does not exist")
    if not takes_instructions(agent):
        raise _refuse(
            "agent_takes_no_instructions",
            f"{agent.name} reads no instruction file: there is nothing to optimize",
        )
    if cost_budget_usd is None and (agent.kind == "real" or agent.model is not None or agent.needs_network):
        # Whatever it is labelled: an agent with a model or a network can spend money.
        raise _refuse(
            "cost_budget_required", f"{agent.name} can reach a model: a session for it needs a cost budget"
        )
    dataset = session.get(DatasetVersion, dataset_version_id)
    if dataset is None:
        raise _refuse("not_found", f"dataset version {dataset_version_id} does not exist")
    if dataset.state != "frozen":
        raise _refuse(
            "dataset_not_frozen", f"{dataset.name} v{dataset.version} is {dataset.state}, not frozen"
        )
    bundle = get_bundle(session, baseline_bundle_id)
    if session.scalar(select(OptimizationSession.id).where(OptimizationSession.name == name)):
        raise _refuse("name_taken", f"an optimization session named {name!r} already exists")

    owner = OptimizationSession(
        id=uuid.uuid4(), name=name, agent_config_id=agent.id, dataset_version_id=dataset.id,
        attempts_per_task=attempts_per_task, max_iterations=max_iterations, attempt_budget=attempt_budget,
        cost_budget_usd=cost_budget_usd, created_by=person,
    )  # fmt: skip
    session.add(owner)
    session.flush()
    now = _now()
    baseline = OptimizationCandidate(
        id=uuid.uuid4(), session_id=owner.id, seq=0, bundle_id=bundle.id, source=BASELINE, state="accepted",
        proposed_by=person, approved_by=person, approved_at=now, decided_at=now,
        decision={"verdict": BASELINE, "reasons": ["the session's starting point: no gate was applied"]},
    )  # fmt: skip
    session.add(baseline)
    session.flush()
    _crown(session, owner, None, baseline.id, BASELINE, person, "the session's starting point")
    admission = _admit(session, owner, DEVELOPMENT, iteration=False)
    if not admission.allowed:
        raise _refuse(admission.code or "refused", admission.reason or "")
    experiment = _queue(session, owner, baseline, DEVELOPMENT, BASELINE)
    session.execute(
        update(OptimizationCandidate)
        .where(OptimizationCandidate.id == baseline.id)
        .values(dev_experiment_id=experiment.id)
    )
    start_experiment(session, experiment.id)
    _done(session, owner, baseline)
    return owner


def propose(
    session: Session, session_id: uuid.UUID, *, content: str, proposed_by: str, note: str = "",
    proposer: str = HUMAN,
) -> OptimizationCandidate:  # fmt: skip
    """Put an instruction file forward as the next candidate. It costs nothing, and nothing runs."""
    owner = _lock(session, session_id)
    person = _person(proposed_by)
    registered = next((each for each in PROPOSERS if each.name == proposer), None)
    if registered is None or not registered.available:
        why = registered.description if registered else f"no proposer is named {proposer!r}"
        raise _refuse("proposer_unavailable", f"a candidate cannot come from {proposer!r}: {why}")
    if len(note) > MAX_TEXT:
        raise _refuse("invalid_request", f"a note holds at most {MAX_TEXT} characters")
    champion = session.get_one(OptimizationCandidate, owner.champion_candidate_id)
    if hashlib.sha256(encode(content)).hexdigest() == champion.bundle.sha256:
        raise _refuse(
            "same_as_champion", "this is the champion's own instruction file: there is nothing to compare"
        )
    bundle = add_bundle(session, owner.candidates[0].bundle.name, content)
    latest = session.scalar(
        select(func.max(OptimizationCandidate.seq)).where(OptimizationCandidate.session_id == owner.id)
    )
    candidate = OptimizationCandidate(
        id=uuid.uuid4(), session_id=owner.id, seq=(latest or 0) + 1, bundle_id=bundle.id, source=proposer,
        state="proposed", note=note.strip(), proposed_by=person,
    )  # fmt: skip
    session.add(candidate)
    _done(session, owner)
    return candidate


def approve(session: Session, candidate_id: uuid.UUID, by: str) -> OptimizationCandidate:
    """A person lets a candidate be evaluated. Nothing is queued here."""
    owner, candidate = _for_change(session, candidate_id)
    transition(
        session, OptimizationCandidate, candidate.id, "approved", approved_by=_person(by), approved_at=_now()
    )
    _done(session, owner, candidate)
    return candidate


def reject(session: Session, candidate_id: uuid.UUID, by: str, reason: str) -> OptimizationCandidate:
    """A person turns a candidate down before it is evaluated. It stays readable, with the reason."""
    owner, candidate = _for_change(session, candidate_id)
    person, why = _person(by), _text(reason, "the reason")
    if candidate.state not in ("proposed", "approved"):
        raise _refuse(
            "invalid_state",
            f"candidate {candidate.seq} is {candidate.state}: only one that has not been evaluated is turned down",
        )
    decision = {"verdict": gate.REJECT, "by": person, "reasons": [f"turned down by {person}: {why}"]}
    transition(session, OptimizationCandidate, candidate.id, "rejected", decision=decision, decided_at=_now())
    _done(session, owner, candidate)
    return candidate


def evaluate(session: Session, candidate_id: uuid.UUID) -> OptimizationCandidate:
    """Queue an approved candidate's development trials, if the session's limits allow it."""
    owner, candidate = _for_change(session, candidate_id)
    if candidate.state != "approved":
        raise _refuse(
            "not_approved",
            f"candidate {candidate.seq} is {candidate.state}: a person approves a candidate before a trial is spent on it",
        )
    admission = _admit(session, owner, DEVELOPMENT, iteration=True)
    if not admission.allowed:
        raise _refuse(admission.code or "refused", admission.reason or "")
    experiment = _queue(session, owner, candidate, DEVELOPMENT, DEVELOPMENT)
    transition(session, OptimizationCandidate, candidate.id, "evaluating", dev_experiment_id=experiment.id)
    start_experiment(session, experiment.id)
    _done(session, owner, candidate)
    return candidate


def _evidence(session: Session, experiment_id: uuid.UUID | None) -> gate.Side:
    """What the gate reads from one experiment: per task, each attempt's checks, outcome and policy results.

    A policy result counts as known only when it was evaluated and read every changed file: one that
    skipped a file cannot say the file is clean. Every policy recorded for the task's repository is
    expected: an attempt with no result under it (its evidence was not collected, or the policy came
    later) has an unknown result, never an empty one.
    """
    attempts = session.scalars(
        select(Attempt)
        .join(Run)
        .where(Run.experiment_id == experiment_id)
        .options(
            selectinload(Attempt.results),
            selectinload(Attempt.task_version),
            selectinload(Attempt.evaluations).selectinload(PolicyEvaluation.policy_version),
            selectinload(Attempt.evaluations).selectinload(PolicyEvaluation.violations),
        )
        .order_by(Attempt.attempt_no)
        .execution_options(populate_existing=True)
    ).all()
    tasks: dict[str, tuple[tuple[str, ...], list[gate.AttemptFacts]]] = {}
    expected: dict[str, list[str]] = {}  # by repository: the policies its attempts should have a result under
    for attempt in attempts:
        task = attempt.task_version
        critical = tuple(each["id"] for each in task.evaluators if each["id"] != task.primary_evaluator)
        solved = metrics.attempt_metric(attempt, metrics.SOLVED)
        repo = task.meta.get("repo", "")
        if repo not in expected:
            expected[repo] = [version.name for version in policies_for(session, repo)]
        policies: dict[str, frozenset[gate.Violation] | None] = dict.fromkeys(expected[repo])
        policies |= {
            evaluation.policy_version.name: frozenset(
                (violation.rule_id, violation.path, violation.detail) for violation in evaluation.violations
            )
            if evaluation.status == "evaluated" and not evaluation.skipped
            else None
            for evaluation in attempt.evaluations
        }
        facts = gate.AttemptFacts(
            attempt.state, metrics.attempt_scores(attempt), solved.value, solved.reason, policies
        )
        tasks.setdefault(task.task_key, (critical, []))[1].append(facts)
    return {key: gate.TaskFacts(critical, tuple(found)) for key, (critical, found) in tasks.items()}


def _ref(candidate: OptimizationCandidate) -> dict[str, Any]:
    return {
        "seq": candidate.seq,
        "candidate_id": str(candidate.id),
        "bundle_sha256": candidate.bundle.sha256,
        "experiment_id": str(candidate.dev_experiment_id),
    }


def decide(session: Session, candidate_id: uuid.UUID) -> OptimizationCandidate:
    """Put a candidate whose development trials have ended to the gate, and act on the verdict.

    Accepted: it becomes champion, and its held-out trials are queued if the limits allow (the decision
    records whether they were, and why not). Rejected or inconclusive: the champion stays. The test's
    seed is fixed (`stats.SEED`) and recorded: a seed the caller could choose could be chosen to pass.
    """
    owner, candidate = _for_change(session, candidate_id)
    if candidate.state != "evaluating":
        raise _refuse("invalid_state", f"candidate {candidate.seq} is {candidate.state}, not being evaluated")
    champion = session.get_one(OptimizationCandidate, owner.champion_candidate_id)
    for each in (champion, candidate):
        if _is_live(session, each.dev_experiment_id):
            raise _refuse(
                "not_finished", f"the development trials of candidate {each.seq} have not ended yet"
            )
    found = gate.decide(
        _evidence(session, champion.dev_experiment_id),
        _evidence(session, candidate.dev_experiment_id),
    )
    simulated = owner.agent_config.kind != "real"
    record: dict[str, Any] = {
        **gate.to_json(found),
        "champion": _ref(champion),
        "candidate": _ref(candidate),
        "simulated": simulated,
        "caveats": [SIMULATED_CAVEAT] if simulated else [],
    }
    admission = None
    if found.verdict == gate.ACCEPT:
        admission = (
            _admit(session, owner, HELD_OUT, iteration=False)
            if _split_size(owner.dataset_version, HELD_OUT)
            else Admission(False, "no_holdout_tasks", "this dataset version has no held-out task")
        )
        record["holdout"] = {"queued": admission.allowed, "code": admission.code, "reason": admission.reason}
    state = {gate.ACCEPT: "accepted", gate.REJECT: "rejected", gate.INCONCLUSIVE: "inconclusive"}[
        found.verdict
    ]
    transition(
        session, OptimizationCandidate, candidate.id, state, decision=record, decided_at=_now(),
        parent_candidate_id=champion.id,
    )  # fmt: skip
    if admission is not None:
        _crown(session, owner, champion.id, candidate.id, "accepted", "gate", found.reasons[-1])
        if admission.allowed:
            experiment = _queue(session, owner, candidate, HELD_OUT, HELD_OUT)
            session.add(
                HoldoutEvaluation(session_id=owner.id, candidate_id=candidate.id, experiment_id=experiment.id)
            )
            session.flush()
            start_experiment(session, experiment.id)
    _done(session, owner, candidate)
    return candidate


def rollback(
    session: Session, session_id: uuid.UUID, to_candidate_id: uuid.UUID, by: str, reason: str
) -> OptimizationSession:
    """Make an earlier champion the champion again. Every champion crowned after it becomes rolled back.

    "After" is the order of the crownings in the champion history, not the candidates' numbers: a candidate
    proposed earlier can have been accepted later. Nothing is erased.
    """
    owner = _lock(session, session_id)
    person, why = _person(by), _text(reason, "the reason")
    target = session.get(OptimizationCandidate, to_candidate_id)
    if target is None or target.session_id != owner.id:
        raise _refuse("not_found", f"session {owner.name} has no candidate {to_candidate_id}")
    session.refresh(target)
    if target.id == owner.champion_candidate_id:
        raise _refuse("already_champion", f"candidate {target.seq} is the champion already")
    if target.state != "accepted":
        raise _refuse(
            "not_accepted",
            f"candidate {target.seq} is {target.state}: only an earlier champion can be restored",
        )
    crownings = session.execute(
        select(ChampionChange.id, ChampionChange.candidate_id)
        .where(ChampionChange.session_id == owner.id)
        .order_by(ChampionChange.id)
    ).all()
    since = max(change for change, crowned in crownings if crowned == target.id)
    after = {crowned for change, crowned in crownings if change > since} - {target.id}
    _crown(session, owner, owner.champion_candidate_id, target.id, "rollback", person, why)
    later = session.scalars(
        select(OptimizationCandidate.id).where(
            OptimizationCandidate.id.in_(after), OptimizationCandidate.state == "accepted"
        )
    ).all()
    for candidate_id in later:
        transition(session, OptimizationCandidate, candidate_id, "rolled_back")
    session.flush()
    session.expire_all()
    return owner


# --- reading a session ----------------------------------------------------------------------------------------


def _outcomes(session: Session, experiment_id: uuid.UUID) -> tuple[str, metrics.MetricRate]:
    """An experiment's state and its solved rate over the attempts that were decided."""
    state = session.scalar(select(Experiment.state).where(Experiment.id == experiment_id)) or ""
    attempts = session.scalars(
        select(Attempt)
        .join(Run)
        .where(Run.experiment_id == experiment_id)
        .options(selectinload(Attempt.results), selectinload(Attempt.task_version))
        .execution_options(populate_existing=True)
    ).all()
    solved = [metrics.attempt_metric(attempt, metrics.SOLVED) for attempt in attempts]
    return state, metrics.rate(metrics.SOLVED, solved)


def _holdout(
    session: Session,
    candidate: OptimizationCandidate,
    evaluation: HoldoutEvaluation | None,
    dataset_look: int,
) -> Holdout:
    if evaluation is None:
        queued = (candidate.decision or {}).get("holdout")
        if candidate.seq == 0:
            return Holdout("sealed", f"{SEALED}; a baseline is not one")
        if queued is None:
            return Holdout("sealed", SEALED)
        return Holdout("not_run", queued.get("reason") or "the held-out trials were not queued")
    look = evaluation.look
    note = (
        None
        if dataset_look == 1
        else f"this is the {_ORDINALS.get(dataset_look, f'{dataset_look}th')} look taken at the held-out "
        "tasks of this dataset version: what was tried after an earlier look was chosen knowing its result, "
        "so this number is no longer independent of those choices and flatters the candidate by an unknown "
        "amount"
    )
    if _is_live(session, evaluation.experiment_id):
        return Holdout("running", None, look, dataset_look, evaluation.experiment_id, note=note)
    _, found = _outcomes(session, evaluation.experiment_id)
    return Holdout(
        "available", None, look, dataset_look, evaluation.experiment_id, found.decided + found.unavailable,
        found.met, found.decided, stats.wilson(found.met, found.decided), note,
    )  # fmt: skip


def view(session: Session, session_id: uuid.UUID) -> SessionView:
    """A session as the page and the command line show it. Entering ended experiments in the ledger is
    part of reading it: the entry is written once, whoever asks first."""
    owner = session.get(OptimizationSession, session_id)
    if owner is None:
        raise _refuse("not_found", f"optimization session {session_id} does not exist")
    session.refresh(owner)
    _settle(session, owner)
    session.flush()
    usage = _usage(session, owner)
    dataset, agent = owner.dataset_version, owner.agent_config
    evaluations = {evaluation.candidate_id: evaluation for evaluation in owner.holdout_evaluations}
    # Every session's looks at this dataset version, in the order they were taken.
    looks = session.scalars(
        select(HoldoutEvaluation.id)
        .join(OptimizationSession, OptimizationSession.id == HoldoutEvaluation.session_id)
        .where(OptimizationSession.dataset_version_id == dataset.id)
        .order_by(HoldoutEvaluation.id)
    ).all()
    order = {evaluation: number for number, evaluation in enumerate(looks, start=1)}
    seqs = {candidate.id: candidate.seq for candidate in owner.candidates}
    candidates = []
    for candidate in owner.candidates:
        development = None
        if candidate.dev_experiment_id:
            state, found = _outcomes(session, candidate.dev_experiment_id)
            development = Development(
                candidate.dev_experiment_id, state, found.decided + found.unavailable, found.met, found.decided,
                found.rate,
            )  # fmt: skip
        bundle = candidate.bundle
        held = evaluations.get(candidate.id)
        candidates.append(
            CandidateView(
                id=candidate.id,
                seq=candidate.seq,
                source=candidate.source,
                state=candidate.state,
                note=candidate.note,
                proposed_by=candidate.proposed_by,
                approved_by=candidate.approved_by,
                approved_at=candidate.approved_at,
                bundle=BundleRef(bundle.id, bundle.name, bundle.version, bundle.sha256, bundle.size_bytes),
                is_champion=candidate.id == owner.champion_candidate_id,
                parent_seq=seqs.get(candidate.parent_candidate_id) if candidate.parent_candidate_id else None,
                development=development,
                decision=_DECISION.validate_python(candidate.decision) if candidate.decision else None,
                decided_at=candidate.decided_at,
                holdout=_holdout(session, candidate, held, order.get(held.id, 0) if held else 0),
                created_at=candidate.created_at,
            )
        )
    simulated = agent.kind != "real"
    attempts = _split_size(dataset, DEVELOPMENT) * owner.attempts_per_task
    return SessionView(
        id=owner.id, name=owner.name, agent_name=agent.name, agent_kind=agent.kind, simulated=simulated,
        caveat=SIMULATED_CAVEAT if simulated else "", dataset_version_id=dataset.id, dataset_name=dataset.name,
        dataset_version=dataset.version, development_tasks=_split_size(dataset, DEVELOPMENT),
        held_out_tasks=_split_size(dataset, HELD_OUT), attempts_per_task=owner.attempts_per_task,
        limits=Limits(
            owner.max_iterations, usage.iterations, owner.attempt_budget, usage.attempts, owner.cost_budget_usd,
            usage.cost_usd, usage.unrecorded, _admission(owner, usage, attempts, iteration=True),
        ),
        champion_seq=seqs[owner.champion_candidate_id],  # type: ignore[index]
        candidates=candidates,
        champion_history=[
            ChampionRow(seqs[change.candidate_id], change.cause, change.actor, change.reason, change.created_at)
            for change in owner.champion_changes
        ],
        ledger=[
            LedgerRow(
                entry.id, entry.kind, entry.purpose, seqs[entry.candidate_id], entry.experiment_id, entry.attempts,
                entry.cost_usd, entry.unrecorded, entry.created_at,
            )
            for entry in owner.ledger
        ],
        holdout_looks=len(evaluations), holdout_looks_on_dataset=len(looks),
        created_by=owner.created_by, created_at=owner.created_at,
    )  # fmt: skip
