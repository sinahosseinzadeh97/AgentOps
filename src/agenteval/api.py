"""The control plane's HTTP API. It never touches Docker and never runs repository code."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteHTTPException

from agenteval import __version__
from agenteval.config import get_settings
from agenteval.db import session_scope
from agenteval.experiments import (
    ExperimentError,
    cancel_experiment,
    create_experiment,
    start_experiment,
)
from agenteval.metrics import solved
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Run
from agenteval.states import InvalidTransition

log = logging.getLogger("agenteval.api")


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


# scope="function": the transaction commits before the response is sent, so a client that reads
# straight after a write sees it, and a failed commit becomes an error response rather than a lie.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
ERROR_STATUS = {"not_found": 404, "queue_full": 429}
HTTP_CODES = {404: "not_found", 405: "method_not_allowed"}


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def domain_error(_: Request, error: ExperimentError) -> JSONResponse:
    return _error(error.code, error.message, ERROR_STATUS.get(error.code, 409))


def state_error(_: Request, error: InvalidTransition) -> JSONResponse:
    return _error("invalid_state", str(error), 409)


def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    parts = [f"{'.'.join(str(part) for part in item['loc'][1:])}: {item['msg']}" for item in error.errors()]
    return _error("invalid_request", "; ".join(parts), 422)


def http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error(HTTP_CODES.get(error.status_code, "http_error"), str(error.detail), error.status_code)


def conflict_error(_: Request, error: IntegrityError) -> JSONResponse:
    log.warning("integrity error: %s", error.orig)
    return _error("conflict", "the request conflicts with existing data", 409)


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable, for programs.")
    message: str = Field(description="For people.")


class ErrorResponse(BaseModel):
    """Every refusal, whatever its cause, has this shape."""

    error: ErrorDetail


router = APIRouter(responses={status: {"model": ErrorResponse} for status in (404, 409, 422)})


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class DatasetOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    state: str
    integrity_hash: str | None
    task_count: int
    frozen_at: datetime | None


class AgentOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    harbor_agent: str
    model: str | None
    verification: str


class AttemptOut(BaseModel):
    id: uuid.UUID
    task_key: str
    attempt_no: int
    state: str
    try_no: int
    network_enforcement: str | None
    exception_type: str | None
    scores: dict[str, float | None] = Field(description="One entry per evaluator; null means not recorded.")
    solved: bool | None = Field(
        description="Null until the attempt is graded, or when a required check is missing."
    )
    cost_usd: Decimal | None
    n_input_tokens: int | None
    n_output_tokens: int | None
    started_at: datetime | None
    finished_at: datetime | None


class RunOut(BaseModel):
    id: uuid.UUID
    agent: AgentOut
    attempts: list[AttemptOut]
    graded: int
    solved: int
    solved_rate: float | None = Field(description="solved / graded; null when nothing is graded.")


class ExperimentSummary(BaseModel):
    id: uuid.UUID
    name: str
    state: str
    dataset_name: str
    dataset_version: int
    attempts_per_task: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ExperimentOut(ExperimentSummary):
    runs: list[RunOut]


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[\w .:-]+$")
    dataset_version_id: uuid.UUID
    agent_config_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    attempts_per_task: int = Field(default=1, ge=1, le=10)


def _dataset_out(dataset: DatasetVersion) -> DatasetOut:
    return DatasetOut(
        id=dataset.id, name=dataset.name, version=dataset.version, state=dataset.state,
        integrity_hash=dataset.integrity_hash, task_count=len(dataset.members), frozen_at=dataset.frozen_at,
    )  # fmt: skip


def _agent_out(agent: AgentConfig) -> AgentOut:
    return AgentOut(
        id=agent.id, name=agent.name, kind=agent.kind, harbor_agent=agent.harbor_agent, model=agent.model,
        verification=agent.verification,
    )  # fmt: skip


def _attempt_out(attempt: Attempt) -> AttemptOut:
    task = attempt.task_version
    scores: dict[str, float | None] = {evaluator["id"]: None for evaluator in task.evaluators}
    scores.update({result.evaluator_id: result.score for result in attempt.results})
    return AttemptOut(
        id=attempt.id, task_key=task.task_key, attempt_no=attempt.attempt_no, state=attempt.state,
        try_no=attempt.try_no, network_enforcement=attempt.network_enforcement,
        exception_type=attempt.exception_type, scores=scores,
        solved=solved(scores, task.primary_evaluator) if attempt.state == "finished" else None,
        cost_usd=attempt.cost_usd, n_input_tokens=attempt.n_input_tokens, n_output_tokens=attempt.n_output_tokens,
        started_at=attempt.started_at, finished_at=attempt.finished_at,
    )  # fmt: skip


def _run_out(run: Run) -> RunOut:
    attempts = [
        _attempt_out(a) for a in sorted(run.attempts, key=lambda a: (a.task_version.task_key, a.attempt_no))
    ]
    graded = [a for a in attempts if a.solved is not None]
    won = sum(1 for a in graded if a.solved)
    return RunOut(
        id=run.id, agent=_agent_out(run.agent_config), attempts=attempts, graded=len(graded), solved=won,
        solved_rate=won / len(graded) if graded else None,
    )  # fmt: skip


def _summary_fields(experiment: Experiment) -> dict[str, Any]:
    return {
        "id": experiment.id, "name": experiment.name, "state": experiment.state,
        "dataset_name": experiment.dataset_version.name, "dataset_version": experiment.dataset_version.version,
        "attempts_per_task": experiment.attempts_per_task, "created_at": experiment.created_at,
        "started_at": experiment.started_at, "finished_at": experiment.finished_at,
    }  # fmt: skip


def _experiment_out(experiment: Experiment) -> ExperimentOut:
    runs = sorted(experiment.runs, key=lambda run: run.agent_config.name)
    return ExperimentOut(**_summary_fields(experiment), runs=[_run_out(run) for run in runs])


ATTEMPTS = selectinload(Experiment.runs).selectinload(Run.attempts)
EXPERIMENT_TREE = (
    selectinload(Experiment.dataset_version),
    selectinload(Experiment.runs).selectinload(Run.agent_config),
    ATTEMPTS.selectinload(Attempt.results),
    ATTEMPTS.selectinload(Attempt.task_version),
)


def _load_experiment(session: Session, experiment_id: uuid.UUID) -> Experiment:
    """The experiment with everything its response needs, in a fixed number of queries."""
    statement = (
        select(Experiment)
        .where(Experiment.id == experiment_id)
        .options(*EXPERIMENT_TREE)
        .execution_options(populate_existing=True)
    )
    experiment = session.scalars(statement).first()
    if experiment is None:
        raise ExperimentError("not_found", f"experiment {experiment_id} does not exist")
    return experiment


def _page[Row, Out](session: Session, statement: Select[Any], limit: int, offset: int,
                    convert: Callable[[Row], Out]) -> Page[Out]:  # fmt: skip
    total = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    rows = session.scalars(statement.limit(limit).offset(offset)).all()
    return Page(items=[convert(row) for row in rows], total=total, limit=limit, offset=offset)


@router.get("/health", tags=["status"])
def health() -> dict[str, str]:
    """The process is up."""
    return {"status": "ok", "version": __version__}


@router.get("/ready", tags=["status"])
def ready(session: SessionDep) -> JSONResponse:
    """The database answers and the pinned Harbor binary is installed."""
    checks = {"database": False, "harbor": get_settings().harbor_bin.is_file()}
    try:
        checks["database"] = session.execute(text("SELECT 1")).scalar() == 1
    except SQLAlchemyError:
        log.warning("readiness: the database did not answer")
    return JSONResponse(
        {"ready": all(checks.values()), "checks": checks}, status_code=200 if all(checks.values()) else 503
    )


@router.get("/datasets", tags=["datasets"])
def list_datasets(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[DatasetOut]:
    statement = (
        select(DatasetVersion)
        .options(selectinload(DatasetVersion.members))
        .order_by(DatasetVersion.name, DatasetVersion.version.desc())
    )
    return _page(session, statement, limit, offset, _dataset_out)


@router.get("/agents", tags=["agents"])
def list_agents(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[AgentOut]:
    return _page(session, select(AgentConfig).order_by(AgentConfig.name), limit, offset, _agent_out)


@router.get("/experiments", tags=["experiments"])
def list_experiments(
    session: SessionDep, limit: Limit = 50, offset: Offset = 0, state: str | None = None
) -> Page[ExperimentSummary]:
    statement = (
        select(Experiment)
        .options(selectinload(Experiment.dataset_version))
        .order_by(Experiment.created_at.desc())
    )
    if state:
        statement = statement.where(Experiment.state == state)
    return _page(session, statement, limit, offset, lambda e: ExperimentSummary(**_summary_fields(e)))


@router.post("/experiments", status_code=201, tags=["experiments"])
def post_experiment(body: ExperimentCreate, session: SessionDep) -> ExperimentOut:
    """Create a draft experiment on a frozen dataset. Nothing runs until it is started."""
    experiment = create_experiment(
        session, body.name, body.dataset_version_id, body.agent_config_ids, body.attempts_per_task
    )
    return _experiment_out(_load_experiment(session, experiment.id))


@router.get("/experiments/{experiment_id}", tags=["experiments"])
def read_experiment(experiment_id: uuid.UUID, session: SessionDep) -> ExperimentOut:
    return _experiment_out(_load_experiment(session, experiment_id))


@router.post("/experiments/{experiment_id}/start", status_code=202, tags=["experiments"])
def post_start(experiment_id: uuid.UUID, session: SessionDep) -> ExperimentOut:
    """Re-verify the dataset's integrity and queue every attempt. A second start is refused."""
    start_experiment(session, experiment_id)
    return _experiment_out(_load_experiment(session, experiment_id))


@router.post("/experiments/{experiment_id}/cancel", status_code=202, tags=["experiments"])
def post_cancel(experiment_id: uuid.UUID, session: SessionDep) -> ExperimentOut:
    """Cancel queued attempts and ask the worker to stop running ones."""
    cancel_experiment(session, experiment_id)
    return _experiment_out(_load_experiment(session, experiment_id))


def create_app() -> FastAPI:
    """Build the application: routes, the error envelope, and CORS for the configured origins only."""
    application = FastAPI(
        title="AgentEval Studio",
        version=__version__,
        summary="Evaluation, observability and optimization for AI coding agents.",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    application.add_exception_handler(ExperimentError, domain_error)
    application.add_exception_handler(InvalidTransition, state_error)
    application.add_exception_handler(RequestValidationError, validation_error)
    application.add_exception_handler(StarletteHTTPException, http_error)
    application.add_exception_handler(IntegrityError, conflict_error)
    application.include_router(router)
    return application


app = create_app()
