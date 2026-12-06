"""The control plane's HTTP API. It never touches Docker, and never runs the code of an agent or of an
imported repository. The one script it starts is a benchmark's own `build.sh`, when a task is built.

It answers only under this machine's own names, and refuses a write that a browser says came from
another site: a page open in the same browser must not be able to drive it.

Experiments and agents are here; repositories, tasks, datasets and the builder are in api_library;
comparing runs is in api_compare; instruction bundles and the optimization loop are in api_optimization;
judges, rubrics and overrides are in api_judging; the agent registry, consent, the audit log, settings
and onboarding are in api_registry.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteHTTPException

from agenteval import __version__
from agenteval.api_compare import router as compare_router
from agenteval.api_evidence import router as evidence_router
from agenteval.api_insights import router as insights_router
from agenteval.api_judging import router as judging_router
from agenteval.api_library import router as library_router
from agenteval.api_optimization import router as optimization_router
from agenteval.api_registry import router as registry_router
from agenteval.api_shared import (
    AGENT_VERSION_FIELD,
    ERROR_RESPONSES,
    EXPERIMENT_TREE,
    PHASES_FIELD,
    AgentOut,
    Limit,
    MetricOut,
    MetricRateOut,
    Offset,
    Page,
    PhasesOut,
    SessionDep,
    agent_out,
    metric_out,
    metric_rates,
    page,
)
from agenteval.builder import BuildError
from agenteval.config import get_settings
from agenteval.evidence import EvidenceError
from agenteval.experiments import (
    ExperimentError,
    cancel_experiment,
    create_experiment,
    start_experiment,
)
from agenteval.metrics import DEFINITIONS, SOLVED, attempt_metric, attempt_scores
from agenteval.models import AgentConfig, Attempt, Experiment, Run
from agenteval.repos import RepoError
from agenteval.states import InvalidTransition
from agenteval.tasks import TaskError

log = logging.getLogger("agenteval.api")


# Bad input is 422 and a missing thing 404; every other refusal clashes with what exists and is 409.
ERROR_STATUS = {
    "not_found": 404,
    "queue_full": 429,
    "bundle_refused": 422,
    "invalid_request": 422,
    "invalid_limit": 422,
    "invalid_override": 422,
    "agent_refused": 422,
    "rubric_refused": 422,
    # A permission nobody gave: consent to a data flow, or approval to spend.
    "consent_required": 403,
    "provider_unknown": 403,
    "spend_not_approved": 403,
}
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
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


def refusal(_: Request, error: TaskError | BuildError | RepoError) -> JSONResponse:
    """A task, build or repository the domain refuses. Bad input is 422; a clash with what exists is 409."""
    code = getattr(error, "code", "build_refused")
    return _error(code, str(error), 422 if code == "repository_refused" else 409)


def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    """Anything nobody planned for still answers in the one envelope, and keeps its details in the log."""
    log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=error)
    return _error("internal", "the server could not complete the request; its log has the details", 500)


async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Refuse a request made under a foreign host name, and a write a browser attributes to another site.

    CORS only stops another site from reading a response; the request itself still runs. A POST with
    no body needs no permission at all, and a foreign name that resolves to 127.0.0.1 (DNS rebinding)
    makes a page same-origin with this API. Both arrive here with a tell-tale header.
    """
    settings = get_settings()
    if request.url.hostname not in settings.allowed_hosts:
        return _error("forbidden_host", "this API answers only under this machine's own names", 403)
    origin = request.headers.get("origin")
    if request.method not in SAFE_METHODS and origin is not None and origin not in settings.cors_origins:
        return _error("forbidden_origin", "writes are accepted only from the web app's own origin", 403)
    return await call_next(request)


def evidence_error(_: Request, error: EvidenceError) -> JSONResponse:
    """Evidence that is not there is 404 with the recorded reason; evidence that changed on disk is 409."""
    return _error(error.code, str(error), 409 if error.code == "artifact_changed" else 404)


def conflict_error(_: Request, error: IntegrityError) -> JSONResponse:
    log.warning("integrity error: %s", error.orig)
    return _error("conflict", "the request conflicts with existing data", 409)


router = APIRouter(responses=ERROR_RESPONSES)


class AttemptOut(BaseModel):
    id: uuid.UUID
    task_key: str
    attempt_no: int
    state: str
    try_no: int
    network_enforcement: str | None
    network_phases: PhasesOut | None = PHASES_FIELD
    agent_version: str | None = AGENT_VERSION_FIELD
    exception_type: str | None
    scores: dict[str, float | None] = Field(description="One entry per evaluator; null means not recorded.")
    solved: bool | None = Field(
        description="Null until the attempt is graded, or when a required check is missing."
    )
    metrics: list[MetricOut] = Field(description="solved, merge-ready and trustworthy, each with its reason.")
    cost_usd: Decimal | None
    n_input_tokens: int | None
    n_output_tokens: int | None
    started_at: datetime | None
    finished_at: datetime | None


class RunBundle(BaseModel):
    """The instruction bundle a run was given: enough to name the exact text."""

    id: uuid.UUID
    name: str
    version: int
    sha256: str


class RunOut(BaseModel):
    id: uuid.UUID
    agent: AgentOut
    instruction_bundle: RunBundle | None = Field(
        description="The instruction file this run was given, if any."
    )
    attempts: list[AttemptOut]
    graded: int
    solved: int
    solved_rate: float | None = Field(description="solved / graded; null when nothing is graded.")
    metrics: list[MetricRateOut]


class ExperimentSummary(BaseModel):
    id: uuid.UUID
    name: str
    state: str
    dataset_name: str
    dataset_version: int
    attempts_per_task: int
    split: str | None = Field(description="development or held-out; null when it runs every task.")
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


def _attempt_out(attempt: Attempt) -> AttemptOut:
    outcomes = [attempt_metric(attempt, metric) for metric in DEFINITIONS]
    return AttemptOut(
        id=attempt.id, task_key=attempt.task_version.task_key, attempt_no=attempt.attempt_no, state=attempt.state,
        try_no=attempt.try_no, network_enforcement=attempt.network_enforcement,
        network_phases=attempt.network_phases, agent_version=attempt.agent_version,
        exception_type=attempt.exception_type, scores=attempt_scores(attempt),
        solved=next(outcome.value for outcome in outcomes if outcome.name == SOLVED),
        metrics=[metric_out(outcome) for outcome in outcomes],
        cost_usd=attempt.cost_usd, n_input_tokens=attempt.n_input_tokens, n_output_tokens=attempt.n_output_tokens,
        started_at=attempt.started_at, finished_at=attempt.finished_at,
    )  # fmt: skip


def _run_out(run: Run) -> RunOut:
    attempts = [
        _attempt_out(a) for a in sorted(run.attempts, key=lambda a: (a.task_version.task_key, a.attempt_no))
    ]
    graded = [a for a in attempts if a.solved is not None]
    won = sum(1 for a in graded if a.solved)
    bundle = run.instruction_bundle
    return RunOut(
        id=run.id, agent=agent_out(run.agent_config),
        instruction_bundle=RunBundle.model_validate(bundle, from_attributes=True) if bundle else None,
        attempts=attempts, graded=len(graded), solved=won,
        solved_rate=won / len(graded) if graded else None, metrics=metric_rates(run.attempts),
    )  # fmt: skip


def _summary_fields(experiment: Experiment) -> dict[str, Any]:
    return {
        "id": experiment.id, "name": experiment.name, "state": experiment.state,
        "dataset_name": experiment.dataset_version.name, "dataset_version": experiment.dataset_version.version,
        "attempts_per_task": experiment.attempts_per_task, "split": experiment.split,
        "created_at": experiment.created_at,
        "started_at": experiment.started_at, "finished_at": experiment.finished_at,
    }  # fmt: skip


def _experiment_out(experiment: Experiment) -> ExperimentOut:
    runs = sorted(experiment.runs, key=lambda run: run.agent_config.name)
    return ExperimentOut(**_summary_fields(experiment), runs=[_run_out(run) for run in runs])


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


@router.get("/agents", tags=["agents"])
def list_agents(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[AgentOut]:
    return page(session, select(AgentConfig).order_by(AgentConfig.name), limit, offset, agent_out)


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
    return page(session, statement, limit, offset, lambda e: ExperimentSummary(**_summary_fields(e)))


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
    application.middleware("http")(guard)
    application.add_exception_handler(Exception, unexpected_error)
    application.add_exception_handler(ExperimentError, domain_error)
    for refused in (TaskError, BuildError, RepoError):
        application.add_exception_handler(refused, refusal)
    application.add_exception_handler(EvidenceError, evidence_error)
    application.add_exception_handler(InvalidTransition, state_error)
    application.add_exception_handler(RequestValidationError, validation_error)
    application.add_exception_handler(StarletteHTTPException, http_error)
    application.add_exception_handler(IntegrityError, conflict_error)
    application.include_router(router)
    application.include_router(library_router)
    application.include_router(evidence_router)
    application.include_router(insights_router)
    application.include_router(compare_router)
    application.include_router(optimization_router)
    application.include_router(judging_router)
    application.include_router(registry_router)
    return application


app = create_app()
