"""HTTP endpoints that look across attempts: the overview, failure labels, and the Architecture Guardian.

Every row names its agent with the agent's kind. A reference or simulated agent calls no model, and
the pages keep those apart from model-backed agents: their results verify the pipeline, not an agent.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import selectinload

from agenteval.api_evidence import PolicyResultOut, policy_result_out
from agenteval.api_shared import (
    ERROR_RESPONSES,
    EXPERIMENT_TREE,
    AgentOut,
    Limit,
    MetricRateOut,
    Offset,
    Page,
    SessionDep,
    agent_out,
    metric_rates,
    page,
)
from agenteval.models import (
    AgentConfig,
    Artifact,
    Attempt,
    Experiment,
    FailureLabel,
    PolicyEvaluation,
    PolicyVersion,
    PolicyViolation,
    Run,
)

router = APIRouter(responses=ERROR_RESPONSES)
ENDED_STATES = ("finished", "infra_failed")  # the states an attempt is classified in
RECENT_EXPERIMENTS = 5


class AttemptRef(BaseModel):
    """Enough to name an attempt in a list and to open it."""

    attempt_id: uuid.UUID
    experiment_id: uuid.UUID
    experiment_name: str
    agent_name: str
    agent_kind: str = Field(description="reference, simulated or real.")
    task_key: str
    attempt_no: int


class FailureRow(AttemptRef):
    label: str
    rule: str
    evidence: dict[str, Any]


class LabelCount(BaseModel):
    label: str
    rule: str
    attempts: int


class AgentFailures(BaseModel):
    agent: AgentOut
    ended: int = Field(description="Attempts of this agent that finished or failed for good.")
    labels: dict[str, int]


class FailureSummary(BaseModel):
    ended: int
    labelled: int = Field(description="Ended attempts with at least one label.")
    labels: list[LabelCount]
    agents: list[AgentFailures]


class GuardianRow(AttemptRef):
    result: PolicyResultOut


class PolicyOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    repo: str
    description: str
    rules: list[dict[str, Any]]
    content_hash: str
    created_at: datetime
    evaluations: int = Field(description="Attempts this version was applied to.")
    violations: int


class RunMetrics(BaseModel):
    run_id: uuid.UUID
    agent: AgentOut
    attempts: int
    metrics: list[MetricRateOut]


class ExperimentMetrics(BaseModel):
    id: uuid.UUID
    name: str
    state: str
    dataset_name: str
    dataset_version: int
    created_at: datetime
    runs: list[RunMetrics]


class EvidenceCounts(BaseModel):
    trajectories: int = Field(description="Attempts with a stored trajectory.")
    labelled_attempts: int
    policy_evaluations: int
    policy_evaluations_unavailable: int
    violations: int


class Overview(BaseModel):
    experiments: dict[str, int] = Field(description="Experiments by state.")
    attempts: dict[str, int] = Field(description="Attempts by state.")
    evidence: EvidenceCounts
    labels: dict[str, int] = Field(description="Attempts per failure label.")
    recent: list[ExperimentMetrics]


def _ref(attempt: Attempt) -> dict[str, Any]:
    run = attempt.run
    return {
        "attempt_id": attempt.id,
        "experiment_id": run.experiment_id,
        "experiment_name": run.experiment.name,
        "agent_name": run.agent_config.name,
        "agent_kind": run.agent_config.kind,
        "task_key": attempt.task_version.task_key,
        "attempt_no": attempt.attempt_no,
    }


def _with_attempt(relation: Any) -> tuple[Any, ...]:
    """Loader options for a row that names its attempt, agent, experiment and task."""
    attempt = selectinload(relation)
    return (
        attempt.selectinload(Attempt.run).selectinload(Run.agent_config),
        attempt.selectinload(Attempt.run).selectinload(Run.experiment),
        attempt.selectinload(Attempt.task_version),
    )


def _in_experiment(statement: Select[Any], attempt_id: Any, experiment_id: uuid.UUID | None) -> Select[Any]:
    """Narrow a query whose rows carry `attempt_id` to one experiment's attempts."""
    if experiment_id is None:
        return statement
    attempts = (
        select(Attempt.id).join(Run, Run.id == Attempt.run_id).where(Run.experiment_id == experiment_id)
    )
    return statement.where(attempt_id.in_(attempts))


@router.get("/failures", tags=["failures"])
def list_failures(
    session: SessionDep,
    limit: Limit = 50,
    offset: Offset = 0,
    experiment_id: uuid.UUID | None = None,
    label: str | None = None,
) -> Page[FailureRow]:
    """Failure labels, newest first, each with the rule that fired and its evidence."""
    statement = select(FailureLabel).options(*_with_attempt(FailureLabel.attempt))
    statement = _in_experiment(statement, FailureLabel.attempt_id, experiment_id)
    if label:
        statement = statement.where(FailureLabel.label == label)
    statement = statement.order_by(
        FailureLabel.created_at.desc(), FailureLabel.attempt_id, FailureLabel.label
    )
    return page(
        session,
        statement,
        limit,
        offset,
        lambda row: FailureRow(**_ref(row.attempt), label=row.label, rule=row.rule, evidence=row.evidence),
    )


@router.get("/failures/summary", tags=["failures"])
def failure_summary(session: SessionDep, experiment_id: uuid.UUID | None = None) -> FailureSummary:
    """How often each label fired, overall and per agent. An agent's counts are over its own ended attempts."""
    ended = _in_experiment(
        select(Run.agent_config_id, func.count()).join(Attempt, Attempt.run_id == Run.id),
        Attempt.id,
        experiment_id,
    ).where(Attempt.state.in_(ENDED_STATES))
    ended_by_agent = dict(session.execute(ended.group_by(Run.agent_config_id)).all())
    labelled = _in_experiment(
        select(func.count(func.distinct(FailureLabel.attempt_id))), FailureLabel.attempt_id, experiment_id
    )
    per_label = _in_experiment(
        select(FailureLabel.label, func.min(FailureLabel.rule), func.count()),
        FailureLabel.attempt_id,
        experiment_id,
    ).group_by(FailureLabel.label)
    per_agent = _in_experiment(
        select(Run.agent_config_id, FailureLabel.label, func.count())
        .join(Attempt, Attempt.id == FailureLabel.attempt_id)
        .join(Run, Run.id == Attempt.run_id),
        FailureLabel.attempt_id,
        experiment_id,
    ).group_by(Run.agent_config_id, FailureLabel.label)
    labels_by_agent: dict[uuid.UUID, dict[str, int]] = {}
    for agent_id, name, count in session.execute(per_agent):
        labels_by_agent.setdefault(agent_id, {})[name] = count
    agents = session.scalars(
        select(AgentConfig).where(AgentConfig.id.in_(ended_by_agent)).order_by(AgentConfig.name)
    ).all()
    return FailureSummary(
        ended=sum(ended_by_agent.values()),
        labelled=session.scalar(labelled) or 0,
        labels=[
            LabelCount(label=name, rule=rule, attempts=count)
            for name, rule, count in sorted(session.execute(per_label), key=lambda row: (-row[2], row[0]))
        ],
        agents=[
            AgentFailures(
                agent=agent_out(a), ended=ended_by_agent[a.id], labels=labels_by_agent.get(a.id, {})
            )
            for a in agents
        ],
    )


@router.get("/guardian", tags=["guardian"])
def list_policy_results(
    session: SessionDep,
    limit: Limit = 50,
    offset: Offset = 0,
    experiment_id: uuid.UUID | None = None,
    policy_version_id: uuid.UUID | None = None,
    violations_only: bool = False,
) -> Page[GuardianRow]:
    """Policy results per attempt, newest first: violations with file and line, or why none could be found."""
    statement = select(PolicyEvaluation).options(
        *_with_attempt(PolicyEvaluation.attempt),
        selectinload(PolicyEvaluation.policy_version),
        selectinload(PolicyEvaluation.violations),
    )
    statement = _in_experiment(statement, PolicyEvaluation.attempt_id, experiment_id)
    if policy_version_id:
        statement = statement.where(PolicyEvaluation.policy_version_id == policy_version_id)
    if violations_only:
        statement = statement.where(PolicyEvaluation.violations.any())
    statement = statement.order_by(
        PolicyEvaluation.created_at.desc(), PolicyEvaluation.attempt_id, PolicyEvaluation.policy_version_id
    )
    return page(
        session,
        statement,
        limit,
        offset,
        lambda row: GuardianRow(**_ref(row.attempt), result=policy_result_out(row)),
    )


@router.get("/policies", tags=["guardian"])
def list_policies(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[PolicyOut]:
    """Every recorded policy version, newest version of each name first. Add one with `aes policy add`."""
    evaluations = dict(
        session.execute(
            select(PolicyEvaluation.policy_version_id, func.count()).group_by(
                PolicyEvaluation.policy_version_id
            )
        ).all()
    )
    violations = dict(
        session.execute(
            select(PolicyViolation.policy_version_id, func.count()).group_by(
                PolicyViolation.policy_version_id
            )
        ).all()
    )
    statement = select(PolicyVersion).order_by(PolicyVersion.name, PolicyVersion.version.desc())
    return page(
        session,
        statement,
        limit,
        offset,
        lambda v: PolicyOut(
            id=v.id,
            name=v.name,
            version=v.version,
            repo=v.repo,
            description=v.content.get("description", ""),
            rules=v.content.get("rules", []),
            content_hash=v.content_hash,
            created_at=v.created_at,
            evaluations=evaluations.get(v.id, 0),
            violations=violations.get(v.id, 0),
        ),
    )


@router.get("/overview", tags=["overview"])
def overview(session: SessionDep) -> Overview:
    """Where things stand: counts by state, the evidence on hand, and the latest experiments' outcomes."""

    def count(statement: Select[Any]) -> int:
        return session.scalar(statement) or 0

    def by(column: Any) -> dict[str, int]:
        return dict(session.execute(select(column, func.count()).group_by(column)).all())

    recent = session.scalars(
        select(Experiment)
        .options(*EXPERIMENT_TREE)
        .order_by(Experiment.created_at.desc())
        .limit(RECENT_EXPERIMENTS)
    ).all()
    stored_trajectories = select(func.count()).where(
        Artifact.kind == "trajectory", Artifact.status == "stored"
    )
    return Overview(
        experiments=by(Experiment.state),
        attempts=by(Attempt.state),
        evidence=EvidenceCounts(
            trajectories=count(stored_trajectories),
            labelled_attempts=count(select(func.count(func.distinct(FailureLabel.attempt_id)))),
            policy_evaluations=count(select(func.count()).select_from(PolicyEvaluation)),
            policy_evaluations_unavailable=count(
                select(func.count())
                .select_from(PolicyEvaluation)
                .where(PolicyEvaluation.status == "unavailable")
            ),
            violations=count(select(func.count()).select_from(PolicyViolation)),
        ),
        labels=by(FailureLabel.label),
        recent=[
            ExperimentMetrics(
                id=experiment.id,
                name=experiment.name,
                state=experiment.state,
                dataset_name=experiment.dataset_version.name,
                dataset_version=experiment.dataset_version.version,
                created_at=experiment.created_at,
                runs=[
                    RunMetrics(
                        run_id=run.id,
                        agent=agent_out(run.agent_config),
                        attempts=len(run.attempts),
                        metrics=metric_rates(run.attempts),
                    )
                    for run in sorted(experiment.runs, key=lambda run: run.agent_config.name)
                ],
            )
            for experiment in recent
        ],
    )
