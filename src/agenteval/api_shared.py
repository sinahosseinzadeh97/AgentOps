"""What every group of endpoints shares: the session, pagination and the one error shape."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator
from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from agenteval import metrics
from agenteval.db import session_scope
from agenteval.models import AgentConfig, Attempt, Experiment, Run


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


# scope="function": the transaction commits before the response is sent, so a client that reads
# straight after a write sees it, and a failed commit becomes an error response rather than a lie.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


_ATTEMPTS = selectinload(Experiment.runs).selectinload(Run.attempts)
# An experiment with everything its metrics need, in a fixed number of queries.
EXPERIMENT_TREE = (
    selectinload(Experiment.dataset_version),
    selectinload(Experiment.runs).selectinload(Run.agent_config),
    _ATTEMPTS.selectinload(Attempt.results),
    _ATTEMPTS.selectinload(Attempt.task_version),
)


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable, for programs.")
    message: str = Field(description="For people.")


class ErrorResponse(BaseModel):
    """Every refusal, whatever its cause, has this shape."""

    error: ErrorDetail


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorResponse} for status in (404, 409, 422)
}


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


def page[Row, Out](session: Session, statement: Select[Any], limit: int, offset: int,
                    convert: Callable[[Row], Out]) -> Page[Out]:  # fmt: skip
    total = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    rows = session.scalars(statement.limit(limit).offset(offset)).all()
    return Page(items=[convert(row) for row in rows], total=total, limit=limit, offset=offset)


class AgentOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str = Field(description="reference, simulated or real. Only real agents call a model.")
    harbor_agent: str
    model: str | None
    verification: str


class MetricOut(BaseModel):
    name: str
    value: bool | None = Field(description="Null when the outcome is unavailable; `reason` then says why.")
    reason: str | None
    missing: list[str] = Field(description="Evaluators the definition reads that have no score.")


class MetricRateOut(BaseModel):
    name: str
    met: int
    decided: int = Field(description="Attempts whose outcome is known. The rate is over these only.")
    unavailable: int
    rate: float | None = Field(description="met / decided; null when nothing was decided, never 0.")
    reasons: dict[str, int] = Field(description="Why attempts were unavailable, with how many each.")


def agent_out(agent: AgentConfig) -> AgentOut:
    return AgentOut(
        id=agent.id,
        name=agent.name,
        kind=agent.kind,
        harbor_agent=agent.harbor_agent,
        model=agent.model,
        verification=agent.verification,
    )


def attempt_scores(attempt: Attempt) -> dict[str, float | None]:
    """One entry per declared evaluator, then whatever else was scored. None means not recorded."""
    scores: dict[str, float | None] = {evaluator["id"]: None for evaluator in attempt.task_version.evaluators}
    scores.update({result.evaluator_id: result.score for result in attempt.results})
    return scores


def attempt_metric(attempt: Attempt, metric: str) -> metrics.MetricValue:
    task = attempt.task_version
    checks = [evaluator["id"] for evaluator in task.evaluators]
    return metrics.evaluate(metric, attempt_scores(attempt), task.primary_evaluator, checks, attempt.state)


def metric_out(value: metrics.MetricValue) -> MetricOut:
    return MetricOut(name=value.name, value=value.value, reason=value.reason, missing=list(value.missing))


def metric_rates(attempts: Iterable[Attempt]) -> list[MetricRateOut]:
    """The three headline outcomes over some attempts, each with what could not be decided and why."""
    attempts = list(attempts)
    rates = [
        metrics.rate(metric, [attempt_metric(attempt, metric) for attempt in attempts])
        for metric in metrics.DEFINITIONS
    ]
    return [
        MetricRateOut(
            name=found.name,
            met=found.met,
            decided=found.decided,
            unavailable=found.unavailable,
            rate=found.rate,
            reasons=found.reasons,
        )
        for found in rates
    ]
