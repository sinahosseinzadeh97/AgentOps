"""What every group of endpoints shares: the session, pagination and the one error shape."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator
from typing import Annotated, Any, Literal

from fastapi import Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from agenteval import metrics
from agenteval.agents import takes_instructions
from agenteval.db import session_scope
from agenteval.metrics import attempt_metric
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
    selectinload(Experiment.runs).selectinload(Run.instruction_bundle),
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
    takes_instructions: bool = Field(
        description="Reads an instruction file, so a run of it can carry a bundle."
    )
    version: str | None = Field(
        description="The release of the agent's tool that every trial installs. Null: none is pinned, and "
        "an agent Harbor installs is then whatever is newest on the day of each trial."
    )


class PhaseOut(BaseModel):
    policy: Literal["none", "no-network"] = Field(
        description="`none`: no network interface at all. `no-network`: Harbor's policy, nothing but `hosts`."
    )
    hosts: list[str] = Field(description="Hosts this worker opened beside the policy.")
    model_host: bool = Field(
        description="True when Harbor was left to open the host of the agent's model itself, beside "
        "`hosts`. Only ever in the agent's phase. Which host that is, is Harbor's choice and is not recorded."
    )


class PhasesOut(BaseModel):
    """What each phase of a trial was launched under."""

    setup: PhaseOut = Field(description="While the agent is set up, and between phases.")
    agent: PhaseOut
    verifier: PhaseOut


PHASES_FIELD = Field(
    description="Null when the trial was not launched, or was recorded before phases were: until "
    "2026-12-06 `harbor-policy` covered the agent's phase only."
)
AGENT_VERSION_FIELD = Field(
    description="The agent's version in this trial, as Harbor recorded it: what the installed tool "
    "reported, or for a pinned agent the version Harbor was asked to install. Null: not recorded."
)


class MetricOut(BaseModel):
    name: str
    value: bool | None = Field(description="Null when the outcome is unavailable; `reason` then says why.")
    reason: str | None
    missing: list[str] = Field(description="Evaluators the definition reads that have no score.")
    judged_by: list[str] = Field(
        description="Where the judged checks behind it got their scores: simulated, model, human. "
        "With `simulated` in it, no real judge ruled."
    )


class MetricRateOut(BaseModel):
    name: str
    met: int
    decided: int = Field(description="Attempts whose outcome is known. The rate is over these only.")
    unavailable: int
    rate: float | None = Field(description="met / decided; null when nothing was decided, never 0.")
    floor: float | None = Field(
        description="met over every attempt: the rate had no undecided attempt met it. Null without attempts."
    )
    reasons: dict[str, int] = Field(description="Why attempts were unavailable, with how many each.")
    judged_by: list[str] = Field(
        description="Where the judged checks behind it got their scores: simulated, model, human. "
        "With `simulated` in it, no real judge ruled."
    )


def agent_out(agent: AgentConfig) -> AgentOut:
    return AgentOut(
        id=agent.id,
        name=agent.name,
        kind=agent.kind,
        harbor_agent=agent.harbor_agent,
        model=agent.model,
        verification=agent.verification,
        takes_instructions=takes_instructions(agent),
        version=version if isinstance(version := agent.kwargs.get("version"), str) else None,
    )


def metric_out(value: metrics.MetricValue) -> MetricOut:
    return MetricOut(
        name=value.name, value=value.value, reason=value.reason, missing=list(value.missing),
        judged_by=list(value.judged_by),
    )  # fmt: skip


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
            judged_by=list(found.judged_by),
            floor=found.floor,
        )
        for found in rates
    ]
