"""HTTP endpoints for comparing runs: the runs there are, a comparison report, and its Markdown export.

A comparison is computed when it is asked for and stored nowhere: the same runs and seed give the same
report. Runs the guard refuses answer 409, and the error's code names the rule.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from agenteval import stats
from agenteval.api_shared import ERROR_RESPONSES, AgentOut, Limit, Offset, Page, SessionDep, agent_out, page
from agenteval.comparison import MAX_RUNS, Report, compare
from agenteval.models import AgentConfig, Experiment, Run
from agenteval.report import to_markdown

router = APIRouter(responses=ERROR_RESPONSES)
RunIds = Annotated[
    list[uuid.UUID],
    Query(
        alias="run",
        min_length=2,
        max_length=MAX_RUNS,
        description="Two or more runs; every pair is compared.",
    ),
]
Metric = Literal["solved", "merge-ready", "trustworthy"]
Seed = Annotated[int, Query(ge=0, le=stats.MAX_SEED, description="For the bootstrap. The report records it.")]


class RunRow(BaseModel):
    """One run, with what decides whether it may be compared with another."""

    run_id: uuid.UUID
    label: str = Field(description="experiment/agent, which `aes compare` also accepts.")
    experiment_id: uuid.UUID
    experiment_name: str
    experiment_state: str
    agent: AgentOut
    dataset_version_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    attempts_per_task: int
    split: str | None = Field(description="development or held-out; null when the run covers every task.")
    created_at: datetime


def _run_row(run: Run) -> RunRow:
    experiment = run.experiment
    return RunRow(
        run_id=run.id,
        label=f"{experiment.name}/{run.agent_config.name}",
        experiment_id=experiment.id,
        experiment_name=experiment.name,
        experiment_state=experiment.state,
        agent=agent_out(run.agent_config),
        dataset_version_id=experiment.dataset_version_id,
        dataset_name=experiment.dataset_version.name,
        dataset_version=experiment.dataset_version.version,
        attempts_per_task=experiment.attempts_per_task,
        split=experiment.split,
        created_at=experiment.created_at,
    )


@router.get("/runs", tags=["compare"])
def list_runs(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[RunRow]:
    """Every run, newest experiment first."""
    statement = (
        select(Run)
        .join(Run.experiment)
        .join(Run.agent_config)
        .options(
            selectinload(Run.agent_config),
            selectinload(Run.experiment).selectinload(Experiment.dataset_version),
        )
        .order_by(Experiment.created_at.desc(), Experiment.id, AgentConfig.name)
    )
    return page(session, statement, limit, offset, _run_row)


@router.get("/compare", tags=["compare"])
def get_comparison(
    session: SessionDep, runs: RunIds, metric: Metric = "solved", seed: Seed = stats.SEED
) -> Report:
    """Compare runs on one outcome: each run's rate with its interval, and every pair's difference and test.

    Runs are compared only on the same frozen dataset version and attempt budget, and a reference or
    simulated agent never against a real one. An attempt whose outcome is unavailable is left out and
    counted. A number the data cannot support is null, with the reason beside it.
    """
    return compare(session, runs, metric, seed)


@router.get("/compare/markdown", tags=["compare"], response_class=PlainTextResponse)
def get_comparison_markdown(
    session: SessionDep, runs: RunIds, metric: Metric = "solved", seed: Seed = stats.SEED
) -> PlainTextResponse:
    """The same report as a Markdown document."""
    text = to_markdown(compare(session, runs, metric, seed))
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")
