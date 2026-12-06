"""Tables. The DDL, constraints and triggers live in migrations/; these classes mirror it."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import BigInteger, ForeignKey, ForeignKeyConstraint, Identity, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        str: Text,
        datetime: TIMESTAMP(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
    }


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


class TaskVersion(Base):
    """An imported task at one content digest. Rows never change (database trigger)."""

    __tablename__ = "task_version"
    id: Mapped[uuid.UUID] = _pk()
    task_key: Mapped[str]
    digest: Mapped[str]
    path: Mapped[str]
    evaluators: Mapped[list[Any]]
    primary_evaluator: Mapped[str]
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = _created()


class TaskValidation(Base):
    """One checker's verdict on one task content. Append-only; the newest row per kind decides."""

    __tablename__ = "task_validation"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    task_key: Mapped[str]
    digest: Mapped[str]
    kind: Mapped[str]
    ok: Mapped[bool]
    report: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()


class Repository(Base):
    """A git repository mirrored read-only into the managed store. Its code is never executed."""

    __tablename__ = "repository"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    source_kind: Mapped[str]
    source: Mapped[str]
    store_path: Mapped[str]
    head_commit: Mapped[str | None]
    default_branch: Mapped[str | None]
    imported_at: Mapped[datetime] = _created()
    profiles: Mapped[list[RepoProfile]] = relationship(cascade="all, delete-orphan")


class RepoProfile(Base):
    """What one profiler version read from one commit. Rows never change (database trigger)."""

    __tablename__ = "repo_profile"
    repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repository.id"), primary_key=True)
    commit_id: Mapped[str] = mapped_column(primary_key=True)
    profiler_version: Mapped[int] = mapped_column(primary_key=True)
    profile: Mapped[dict[str, Any]]
    fix_candidates: Mapped[list[Any]]
    created_at: Mapped[datetime] = _created()


class DatasetVersion(Base):
    """A named, versioned set of task versions. Frozen versions cannot change (database triggers)."""

    __tablename__ = "dataset_version"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    version: Mapped[int]
    state: Mapped[str] = mapped_column(default="draft")
    integrity_hash: Mapped[str | None]
    created_at: Mapped[datetime] = _created()
    frozen_at: Mapped[datetime | None]
    members: Mapped[list[DatasetVersionTask]] = relationship(cascade="all, delete-orphan")


class DatasetVersionTask(Base):
    __tablename__ = "dataset_version_task"
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_version.id"), primary_key=True)
    task_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("task_version.id"), primary_key=True)
    split: Mapped[str] = mapped_column(default="development")
    task_version: Mapped[TaskVersion] = relationship()


class AgentConfig(Base):
    """How to run one agent. `kind` separates reference and simulated agents from real ones for good."""

    __tablename__ = "agent_config"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    kind: Mapped[str]
    harbor_agent: Mapped[str]
    model: Mapped[str | None]
    kwargs: Mapped[dict[str, Any]] = mapped_column(default=dict)
    needs_network: Mapped[bool] = mapped_column(default=False)
    config_hash: Mapped[str]
    verification: Mapped[str] = mapped_column(default="unverified")
    provider: Mapped[str | None]  # who the agent sends data to; None for an agent that calls no model
    credential_env: Mapped[str | None]  # the NAME of the variable holding its credential, never the value
    registered_by: Mapped[str] = mapped_column(default="system")
    created_at: Mapped[datetime] = _created()


class Experiment(Base):
    __tablename__ = "experiment"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_version.id"))
    attempts_per_task: Mapped[int]
    split: Mapped[str | None]  # None: every task. Otherwise only that split's tasks; never changes
    state: Mapped[str] = mapped_column(default="draft")
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    dataset_version: Mapped[DatasetVersion] = relationship()
    runs: Mapped[list[Run]] = relationship(cascade="all, delete-orphan", back_populates="experiment")


class InstructionBundle(Base):
    """The instruction file an agent run is given, at one content. Rows never change (database trigger)."""

    __tablename__ = "instruction_bundle"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    version: Mapped[int]
    content: Mapped[str] = mapped_column(deferred=True)  # up to 64 KiB: loaded only where the text is needed
    sha256: Mapped[str]
    size_bytes: Mapped[int]
    created_at: Mapped[datetime] = _created()


class Run(Base):
    """One agent configuration within an experiment, with the instruction bundle it was given, if any."""

    __tablename__ = "run"
    id: Mapped[uuid.UUID] = _pk()
    experiment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment.id"))
    agent_config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_config.id"))
    instruction_bundle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instruction_bundle.id"))
    experiment: Mapped[Experiment] = relationship(back_populates="runs")
    agent_config: Mapped[AgentConfig] = relationship()
    instruction_bundle: Mapped[InstructionBundle | None] = relationship()
    attempts: Mapped[list[Attempt]] = relationship(cascade="all, delete-orphan", back_populates="run")


class Attempt(Base):
    """One agent run on one task. Usage columns stay NULL when the agent reports none: unavailable, not zero."""

    __tablename__ = "attempt"
    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("run.id"))
    task_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("task_version.id"))
    attempt_no: Mapped[int]
    state: Mapped[str] = mapped_column(default="pending")
    try_no: Mapped[int] = mapped_column(default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    network_enforcement: Mapped[str | None]
    # What each phase was launched under (harbor.network_phases). NULL: not launched, or recorded before
    # the phases were: until 2026-12-06 `harbor-policy` covered the agent's phase only.
    network_phases: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    agent_version: Mapped[str | None]  # what the agent's tool reported in this trial; NULL: not recorded
    exception_type: Mapped[str | None]
    trial_dir: Mapped[str | None]
    n_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    n_cache_tokens: Mapped[int | None] = mapped_column(BigInteger)
    n_output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    run: Mapped[Run] = relationship(back_populates="attempts")
    task_version: Mapped[TaskVersion] = relationship()
    results: Mapped[list[EvaluatorResult]] = relationship(cascade="all, delete-orphan")
    artifacts: Mapped[list[Artifact]] = relationship(cascade="all, delete-orphan", order_by="Artifact.kind")
    labels: Mapped[list[FailureLabel]] = relationship(
        cascade="all, delete-orphan", order_by="FailureLabel.label"
    )
    evaluations: Mapped[list[PolicyEvaluation]] = relationship(cascade="all, delete-orphan")
    assessments: Mapped[list[JudgeAssessment]] = relationship(order_by="JudgeAssessment.id", viewonly=True)
    overrides: Mapped[list[HumanOverride]] = relationship(order_by="HumanOverride.id", viewonly=True)
    events: Mapped[list[AttemptEvent]] = relationship(
        cascade="all, delete-orphan", order_by="AttemptEvent.id"
    )


class EvaluatorResult(Base):
    """One evaluator's score for one attempt. `missing` means the verifier recorded none.

    `source` is set for a judged check only: where its score came from (simulated, model or human).
    """

    __tablename__ = "evaluator_result"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"), primary_key=True)
    evaluator_id: Mapped[str] = mapped_column(primary_key=True)
    score: Mapped[float | None]
    status: Mapped[str]
    source: Mapped[str | None]


class Job(Base):
    """A queued execution of one attempt try. At most one live job per attempt (partial unique index)."""

    __tablename__ = "job"
    id: Mapped[uuid.UUID] = _pk()
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"))
    try_no: Mapped[int]
    state: Mapped[str] = mapped_column(default="queued")
    idempotency_key: Mapped[str]
    harbor_pid: Mapped[int | None]
    created_at: Mapped[datetime] = _created()
    claimed_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None]
    attempt: Mapped[Attempt] = relationship()


class Artifact(Base):
    """One redacted file of an attempt's evidence, or the reason there is none. Rows never change."""

    __tablename__ = "artifact"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    status: Mapped[str]
    reason: Mapped[str | None]
    path: Mapped[str | None]
    sha256: Mapped[str | None]
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    redactions: Mapped[dict[str, Any]] = mapped_column(default=dict)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = _created()


class FailureLabel(Base):
    """Why an attempt fell short, as one deterministic rule decided it, with what made the rule fire."""

    __tablename__ = "failure_label"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"), primary_key=True)
    label: Mapped[str] = mapped_column(primary_key=True)
    rule: Mapped[str]
    classifier_version: Mapped[int]
    evidence: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()
    attempt: Mapped[Attempt] = relationship(viewonly=True)


class PolicyVersion(Base):
    """An architecture policy at one content. Rows never change (database trigger)."""

    __tablename__ = "policy_version"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    version: Mapped[int]
    repo: Mapped[str]
    content: Mapped[dict[str, Any]]
    content_hash: Mapped[str]
    created_at: Mapped[datetime] = _created()


class PolicyEvaluation(Base):
    """That one policy version was applied to one attempt. `unavailable` is never "no violations"."""

    __tablename__ = "policy_evaluation"
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"), primary_key=True)
    policy_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policy_version.id"), primary_key=True)
    status: Mapped[str]
    reason: Mapped[str | None]
    files_checked: Mapped[int] = mapped_column(default=0)
    skipped: Mapped[list[Any]] = mapped_column(default=list)
    created_at: Mapped[datetime] = _created()
    policy_version: Mapped[PolicyVersion] = relationship()
    attempt: Mapped[Attempt] = relationship(viewonly=True)
    violations: Mapped[list[PolicyViolation]] = relationship(
        cascade="all, delete-orphan", order_by="PolicyViolation.id"
    )


class PolicyViolation(Base):
    __tablename__ = "policy_violation"
    __table_args__ = (
        ForeignKeyConstraint(
            ["attempt_id", "policy_version_id"],
            ["policy_evaluation.attempt_id", "policy_evaluation.policy_version_id"],
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    attempt_id: Mapped[uuid.UUID]
    policy_version_id: Mapped[uuid.UUID]
    rule_id: Mapped[str]
    kind: Mapped[str]
    path: Mapped[str]
    line: Mapped[int | None]
    detail: Mapped[str]


class AttemptEvent(Base):
    """A lifecycle phase of one try, relayed from Harbor. Each event happens once per try."""

    __tablename__ = "attempt_event"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"))
    try_no: Mapped[int]
    event: Mapped[str]
    at: Mapped[datetime]
    created_at: Mapped[datetime] = _created()


class OptimizationSession(Base):
    """One loop improving one agent's instruction file on one frozen dataset version. Its limits never change."""

    __tablename__ = "optimization_session"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str]
    agent_config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_config.id"))
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_version.id"))
    attempts_per_task: Mapped[int]
    max_iterations: Mapped[int]
    attempt_budget: Mapped[int]
    cost_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))  # None: no cost budget
    champion_candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("optimization_candidate.id", use_alter=True)
    )
    created_by: Mapped[str]
    created_at: Mapped[datetime] = _created()
    agent_config: Mapped[AgentConfig] = relationship()
    dataset_version: Mapped[DatasetVersion] = relationship()
    candidates: Mapped[list[OptimizationCandidate]] = relationship(
        order_by="OptimizationCandidate.seq", foreign_keys="OptimizationCandidate.session_id"
    )
    champion_changes: Mapped[list[ChampionChange]] = relationship(order_by="ChampionChange.id")
    holdout_evaluations: Mapped[list[HoldoutEvaluation]] = relationship(order_by="HoldoutEvaluation.id")
    ledger: Mapped[list[LedgerEntry]] = relationship(order_by="LedgerEntry.id")


class OptimizationCandidate(Base):
    """A proposed instruction bundle. `seq` 0 is the baseline. Never deleted; its decision never changes."""

    __tablename__ = "optimization_candidate"
    id: Mapped[uuid.UUID] = _pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_session.id"))
    seq: Mapped[int]
    bundle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("instruction_bundle.id"))
    source: Mapped[str]
    state: Mapped[str] = mapped_column(default="proposed")
    note: Mapped[str] = mapped_column(default="")
    proposed_by: Mapped[str]
    approved_by: Mapped[str | None]
    approved_at: Mapped[datetime | None]
    parent_candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("optimization_candidate.id"))
    dev_experiment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("experiment.id"))
    decision: Mapped[dict[str, Any] | None]
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()
    bundle: Mapped[InstructionBundle] = relationship()
    dev_experiment: Mapped[Experiment | None] = relationship()


class ChampionChange(Base):
    """That a candidate became champion, and why. Append-only: the last row of a session is its champion."""

    __tablename__ = "champion_change"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_session.id"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_candidate.id"))
    cause: Mapped[str]
    actor: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = _created()


class HoldoutEvaluation(Base):
    """That a session ran the held-out tasks for an accepted candidate. Append-only; the database numbers it."""

    __tablename__ = "holdout_evaluation"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_session.id"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_candidate.id"))
    experiment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment.id"))
    look: Mapped[int] = mapped_column(default=0)  # set by the database: the nth look of the session
    created_at: Mapped[datetime] = _created()
    experiment: Mapped[Experiment] = relationship()


class LedgerEntry(Base):
    """Trials a session queued (`reserved`) or what they turned out to cost (`settled`). Append-only.

    A settled entry's `cost_usd` is None when no trial recorded a cost: unavailable, never zero.
    """

    __tablename__ = "ledger_entry"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_session.id"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("optimization_candidate.id"))
    experiment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiment.id"))
    kind: Mapped[str]
    purpose: Mapped[str]
    attempts: Mapped[int]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    unrecorded: Mapped[int | None]
    note: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = _created()


class Rubric(Base):
    """What a judge is asked for one check, at one content. Rows never change (database trigger)."""

    __tablename__ = "rubric"
    id: Mapped[uuid.UUID] = _pk()
    check_id: Mapped[str]
    version: Mapped[int]
    content: Mapped[dict[str, Any]]
    content_hash: Mapped[str]
    created_at: Mapped[datetime] = _created()


class JudgeAssessment(Base):
    """One judge's answer about one check of one attempt, or why there is none. Append-only."""

    __tablename__ = "judge_assessment"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"))
    check_id: Mapped[str]
    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rubric.id"))
    judge: Mapped[str]
    judge_kind: Mapped[str]
    judge_config_hash: Mapped[str]
    status: Mapped[str]
    score: Mapped[float | None]
    reason_code: Mapped[str | None]
    reason: Mapped[str | None]
    output: Mapped[dict[str, Any] | None]
    request_sha256: Mapped[str | None]
    request_bytes: Mapped[int | None]
    requested_by: Mapped[str]
    created_at: Mapped[datetime] = _created()
    rubric: Mapped[Rubric] = relationship()


class HumanOverride(Base):
    """A person's ruling on one check of one attempt. Append-only; the newest one decides."""

    __tablename__ = "human_override"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"))
    check_id: Mapped[str]
    score: Mapped[float]
    reason: Mapped[str]
    actor: Mapped[str]
    replaced: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _created()


class JudgeDryRun(Base):
    """A judge request that was built and measured, and not sent. Append-only."""

    __tablename__ = "judge_dry_run"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("attempt.id"))
    check_id: Mapped[str]
    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rubric.id"))
    judge: Mapped[str]
    status: Mapped[str]
    reason: Mapped[str | None]
    request_sha256: Mapped[str | None]
    request_bytes: Mapped[int | None]
    payload_bytes: Mapped[int | None]
    requested_by: Mapped[str]
    created_at: Mapped[datetime] = _created()


class Consent(Base):
    """That a person allows one class of data to go to one provider. Revoked once, never deleted."""

    __tablename__ = "consent"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str]
    data_class: Mapped[str]
    granted_by: Mapped[str]
    note: Mapped[str] = mapped_column(default="")
    granted_at: Mapped[datetime] = mapped_column(server_default=func.now())
    revoked_by: Mapped[str | None]
    revoked_at: Mapped[datetime | None]


class AuditEntry(Base):
    """What a person decided. Written by database triggers, never by the service. Append-only."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor: Mapped[str]
    action: Mapped[str]
    subject: Mapped[str]
    detail: Mapped[dict[str, Any]]
