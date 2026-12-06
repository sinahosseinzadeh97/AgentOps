"""HTTP endpoints for one attempt's evidence: its trace, its artifacts, and what a metric was computed from.

Everything served here comes from the database and the redacted artifact store. The trial folder
Harbor wrote is never opened by the API, and a stored file that no longer matches its recorded hash
is refused. Steps are parsed from the stored trajectory on demand; there is no table of events.

The lifecycle stream is the one `async def` endpoint (ADR 0005). It reaches the database only
through a thread, with a session of its own for each poll.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from agenteval import metrics
from agenteval.api_shared import (
    AGENT_VERSION_FIELD,
    ERROR_RESPONSES,
    PHASES_FIELD,
    AgentOut,
    Limit,
    MetricOut,
    MetricRateOut,
    Offset,
    PhasesOut,
    SessionDep,
    agent_out,
    metric_out,
    metric_rates,
)
from agenteval.config import get_settings
from agenteval.db import session_scope
from agenteval.evidence import DIFF, FACTS, OUTPUT, TRAJECTORY, EvidenceError, read_artifact
from agenteval.metrics import attempt_metric, attempt_scores
from agenteval.models import Artifact, Attempt, AttemptEvent, Experiment, PolicyEvaluation, Run
from agenteval.trajectory import parse, view

router = APIRouter(responses=ERROR_RESPONSES)

Metric = Literal["solved", "merge-ready", "trustworthy"]
ArtifactKind = Literal["trajectory", "diff", "verifier-facts", "verifier-output"]
TEXT_LIMIT = 400_000  # characters of one artifact returned in a response
STREAM_POLL_SECONDS = 1.0
STREAM_HEARTBEAT_SECONDS = 15.0
LIVE_STATES = frozenset({"draft", "running"})  # an experiment in one of these can still start trials
SOURCE = "MergeReady-Bench (Kattakinda, Wang, Feizi; arXiv 2612.02506)"
# The artifacts each outcome's evaluators read.
EVIDENCE_OF: dict[str, tuple[str, ...]] = {
    metrics.SOLVED: (FACTS, OUTPUT, DIFF),
    metrics.MERGE_READY: (FACTS, OUTPUT, DIFF),
    metrics.TRUSTWORTHY: (TRAJECTORY, FACTS),
}


class ArtifactOut(BaseModel):
    kind: str
    status: str = Field(description="stored, or unavailable with the reason.")
    reason: str | None
    size_bytes: int | None
    sha256: str | None
    redactions: dict[str, int] = Field(
        description="How many secrets of each kind were removed before storage."
    )


class LabelOut(BaseModel):
    label: str
    rule: str = Field(description="The rule that fired, in words.")
    classifier_version: int
    evidence: dict[str, Any] = Field(description="What made the rule fire.")


class ViolationOut(BaseModel):
    rule_id: str
    kind: str
    path: str
    line: int | None = Field(description="Null for a rule about the path itself.")
    detail: str
    reason: str = Field(description="Why the policy has this rule.")


class PolicyResultOut(BaseModel):
    policy: str
    version: int
    status: str = Field(description="evaluated, or unavailable with the reason. Unavailable is never clean.")
    reason: str | None
    files_checked: int
    skipped: list[dict[str, str]] = Field(description="Changed files a rule could not read, with the reason.")
    violations: list[ViolationOut]


class EventOut(BaseModel):
    id: int
    attempt_id: uuid.UUID
    try_no: int
    event: str
    at: datetime


class AttemptDetail(BaseModel):
    id: uuid.UUID
    experiment_id: uuid.UUID
    experiment_name: str
    run_id: uuid.UUID
    agent: AgentOut
    task_key: str
    task_category: str | None
    attempt_no: int
    state: str
    try_no: int
    network_enforcement: str | None
    network_phases: PhasesOut | None = PHASES_FIELD
    agent_version: str | None = AGENT_VERSION_FIELD
    agent_version_logged: str | None = Field(
        description="The agent's version as its stored trajectory names it: the tool's own word, written "
        "during the run. For a pinned agent `agent_version` is the version Harbor was asked to install, so "
        "this is the independent reading. Null without a trajectory."
    )
    exception_type: str | None
    scores: dict[str, float | None]
    metrics: list[MetricOut]
    evidence_collected: bool = Field(
        description="False when the attempt has not ended, or collecting failed."
    )
    artifacts: list[ArtifactOut]
    trajectory: dict[str, Any] | None = Field(
        description="Counts taken at ingest; null without a trajectory."
    )
    labels: list[LabelOut]
    policies: list[PolicyResultOut]
    events: list[EventOut]
    started_at: datetime | None
    finished_at: datetime | None


class ToolCallOut(BaseModel):
    id: str | None
    name: str
    arguments: str


class ObservationOut(BaseModel):
    call_id: str | None
    content: str


class StepOut(BaseModel):
    step_id: int
    source: str
    timestamp: str | None
    model_name: str | None
    message: str
    reasoning: str | None
    tool_calls: list[ToolCallOut]
    observations: list[ObservationOut]
    truncated: bool


class TraceOut(BaseModel):
    schema_version: str
    agent_name: str | None
    simulated: bool = Field(description="True when the trajectory says no model produced it.")
    redactions: dict[str, int]
    steps: list[StepOut]
    total: int
    limit: int
    offset: int


class ArtifactContent(ArtifactOut):
    text: str
    truncated: bool


class CheckOut(BaseModel):
    evaluator_id: str
    kind: str = Field(description="code or judge.")
    score: float | None
    status: str = Field(description="scored, missing (the verifier recorded none) or not-run (no judge yet).")
    source: str | None = Field(description="For a judged check: simulated, model or human. Null otherwise.")
    feedback: str | None = Field(description="What the verifier wrote about this check, redacted.")


class Explanation(BaseModel):
    attempt_id: uuid.UUID
    metric: str
    value: bool | None
    reason: str | None = Field(description="Why the value is unavailable.")
    definition: str
    source: str
    evaluators: list[CheckOut] = Field(description="Every evaluator result the definition reads.")
    artifacts: list[ArtifactOut] = Field(description="The stored evidence those results rest on.")
    evidence_collected: bool


class AttemptValue(BaseModel):
    attempt_id: uuid.UUID
    task_key: str
    attempt_no: int
    value: bool | None
    reason: str | None


class RateExplanation(BaseModel):
    run_id: uuid.UUID
    agent: AgentOut
    metric: str
    definition: str
    source: str
    rate: MetricRateOut
    attempts: list[AttemptValue]


ATTEMPT_TREE = (
    selectinload(Attempt.run).selectinload(Run.agent_config),
    selectinload(Attempt.run).selectinload(Run.experiment),
    selectinload(Attempt.task_version),
    selectinload(Attempt.results),
    selectinload(Attempt.artifacts),
    selectinload(Attempt.labels),
    selectinload(Attempt.evaluations).selectinload(PolicyEvaluation.policy_version),
    selectinload(Attempt.evaluations).selectinload(PolicyEvaluation.violations),
    selectinload(Attempt.events),
)


def _attempt(session: Session, attempt_id: uuid.UUID) -> Attempt:
    attempt = session.scalars(select(Attempt).where(Attempt.id == attempt_id).options(*ATTEMPT_TREE)).first()
    if attempt is None:
        raise HTTPException(404, f"attempt {attempt_id} does not exist")
    return attempt


def artifact_out(artifact: Artifact) -> ArtifactOut:
    return ArtifactOut(
        kind=artifact.kind,
        status=artifact.status,
        reason=artifact.reason,
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
        redactions=artifact.redactions,
    )


def policy_result_out(evaluation: PolicyEvaluation) -> PolicyResultOut:
    version = evaluation.policy_version
    reasons = {rule["id"]: rule.get("reason", "") for rule in version.content.get("rules", [])}
    return PolicyResultOut(
        policy=version.name,
        version=version.version,
        status=evaluation.status,
        reason=evaluation.reason,
        files_checked=evaluation.files_checked,
        skipped=evaluation.skipped,
        violations=[
            ViolationOut(
                rule_id=v.rule_id,
                kind=v.kind,
                path=v.path,
                line=v.line,
                detail=v.detail,
                reason=reasons.get(v.rule_id, ""),
            )
            for v in evaluation.violations
        ],
    )


def _stored(attempt: Attempt, kind: str) -> Artifact:
    """The attempt's artifact row of this kind. EvidenceError when evidence was never collected."""
    artifact = next((a for a in attempt.artifacts if a.kind == kind), None)
    if artifact is None:
        state = attempt.state.replace("_", " ")
        raise EvidenceError(f"no evidence was collected for this attempt (it is {state})")
    return artifact


def _feedback(attempt: Attempt) -> dict[str, str]:
    """What the verifier wrote per check, from the stored facts. Empty when there are none."""
    facts = next((a for a in attempt.artifacts if a.kind == FACTS and a.status == "stored"), None)
    if facts is None:
        return {}
    checks = json.loads(read_artifact(facts, get_settings())).get("checks")
    found = checks if isinstance(checks, dict) else {}
    return {
        name: check["feedback"]
        for name, check in found.items()
        if isinstance(check, dict) and isinstance(check.get("feedback"), str)
    }


def _checks(attempt: Attempt, evaluators: list[str]) -> list[CheckOut]:
    scores, feedback = attempt_scores(attempt), _feedback(attempt)
    declared = {evaluator["id"] for evaluator in attempt.task_version.evaluators} - metrics.JUDGES
    sources = {result.evaluator_id: result.source for result in attempt.results}
    checks = []
    for name in evaluators:
        score = scores.get(name)
        status = "scored" if score is not None else "missing" if name in declared else "not-run"
        kind = "judge" if name in metrics.JUDGES else "code"
        checks.append(
            CheckOut(
                evaluator_id=name,
                kind=kind,
                score=score,
                status=status,
                source=sources.get(name),
                feedback=feedback.get(name),
            )
        )
    return checks


@router.get("/attempts/{attempt_id}", tags=["evidence"])
def read_attempt(attempt_id: uuid.UUID, session: SessionDep) -> AttemptDetail:
    """One attempt with the evidence recorded for it. Reads the database only."""
    attempt = _attempt(session, attempt_id)
    task, run = attempt.task_version, attempt.run
    trajectory = next(
        (a.meta for a in attempt.artifacts if a.kind == TRAJECTORY and a.status == "stored"), None
    )
    named = (trajectory or {}).get("agent")
    logged = named.get("version") if isinstance(named, dict) else None
    return AttemptDetail(
        id=attempt.id,
        experiment_id=run.experiment_id,
        experiment_name=run.experiment.name,
        run_id=run.id,
        agent=agent_out(run.agent_config),
        task_key=task.task_key,
        task_category=task.meta.get("category"),
        attempt_no=attempt.attempt_no,
        state=attempt.state,
        try_no=attempt.try_no,
        network_enforcement=attempt.network_enforcement,
        network_phases=attempt.network_phases,
        agent_version=attempt.agent_version,
        agent_version_logged=logged if isinstance(logged, str) else None,
        exception_type=attempt.exception_type,
        scores=attempt_scores(attempt),
        metrics=[metric_out(attempt_metric(attempt, metric)) for metric in metrics.DEFINITIONS],
        evidence_collected=bool(attempt.artifacts),
        artifacts=[artifact_out(artifact) for artifact in attempt.artifacts],
        trajectory=trajectory,
        labels=[
            LabelOut(label=l.label, rule=l.rule, classifier_version=l.classifier_version, evidence=l.evidence)
            for l in attempt.labels
        ],
        policies=[policy_result_out(evaluation) for evaluation in attempt.evaluations],
        events=[
            EventOut(id=e.id, attempt_id=e.attempt_id, try_no=e.try_no, event=e.event, at=e.at)
            for e in attempt.events
        ],
        started_at=attempt.started_at,
        finished_at=attempt.finished_at,
    )


@router.get("/attempts/{attempt_id}/trace", tags=["evidence"])
def read_trace(attempt_id: uuid.UUID, session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> TraceOut:
    """Steps of the stored, redacted trajectory, parsed on demand."""
    artifact = _stored(_attempt(session, attempt_id), TRAJECTORY)
    trajectory = parse(read_artifact(artifact, get_settings()))
    steps, total = view(trajectory, offset, limit)
    return TraceOut(
        schema_version=artifact.meta["schema_version"],
        agent_name=artifact.meta["agent"]["name"],
        simulated=artifact.meta["simulated"],
        redactions=artifact.redactions,
        steps=[StepOut(**step) for step in steps],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/attempts/{attempt_id}/artifacts/{kind}", tags=["evidence"])
def read_artifact_content(attempt_id: uuid.UUID, kind: ArtifactKind, session: SessionDep) -> ArtifactContent:
    """One stored artifact as text: the diff, the verifier's facts or output, or the whole trajectory."""
    artifact = _stored(_attempt(session, attempt_id), kind)
    text = read_artifact(artifact, get_settings()).decode("utf-8", errors="replace")
    return ArtifactContent(
        **artifact_out(artifact).model_dump(), text=text[:TEXT_LIMIT], truncated=len(text) > TEXT_LIMIT
    )


@router.get("/attempts/{attempt_id}/checks", tags=["evidence"])
def read_checks(attempt_id: uuid.UUID, session: SessionDep) -> list[CheckOut]:
    """Every declared check with its score and what the verifier wrote about it."""
    attempt = _attempt(session, attempt_id)
    return _checks(attempt, [evaluator["id"] for evaluator in attempt.task_version.evaluators])


@router.get("/attempts/{attempt_id}/explain/{metric}", tags=["evidence"])
def explain_attempt(attempt_id: uuid.UUID, metric: Metric, session: SessionDep) -> Explanation:
    """For one outcome of one attempt: the evaluator results and the artifacts it was computed from."""
    attempt = _attempt(session, attempt_id)
    value = attempt_metric(attempt, metric)
    kinds = EVIDENCE_OF[metric]
    return Explanation(
        attempt_id=attempt.id,
        metric=metric,
        value=value.value,
        reason=value.reason,
        definition=metrics.DEFINITIONS[metric],
        source=SOURCE,
        evaluators=_checks(attempt, list(value.requires)),
        artifacts=sorted(
            (artifact_out(a) for a in attempt.artifacts if a.kind in kinds), key=lambda a: kinds.index(a.kind)
        ),
        evidence_collected=bool(attempt.artifacts),
    )


@router.get("/runs/{run_id}/explain/{metric}", tags=["evidence"])
def explain_run(run_id: uuid.UUID, metric: Metric, session: SessionDep) -> RateExplanation:
    """For one agent's rate: every attempt that counted, and every attempt that could not be decided."""
    run = session.scalars(
        select(Run)
        .where(Run.id == run_id)
        .options(
            selectinload(Run.agent_config),
            selectinload(Run.attempts).selectinload(Attempt.results),
            selectinload(Run.attempts).selectinload(Attempt.task_version),
        )
    ).first()
    if run is None:
        raise HTTPException(404, f"run {run_id} does not exist")
    attempts = sorted(run.attempts, key=lambda a: (a.task_version.task_key, a.attempt_no))
    values = [(attempt, attempt_metric(attempt, metric)) for attempt in attempts]
    return RateExplanation(
        run_id=run.id,
        agent=agent_out(run.agent_config),
        metric=metric,
        definition=metrics.DEFINITIONS[metric],
        source=SOURCE,
        rate=next(rate for rate in metric_rates(attempts) if rate.name == metric),
        attempts=[
            AttemptValue(
                attempt_id=attempt.id,
                task_key=attempt.task_version.task_key,
                attempt_no=attempt.attempt_no,
                value=value.value,
                reason=value.reason,
            )
            for attempt, value in values
        ],
    )


ACTIVE_STATES = ("pending", "running")  # an attempt in one of these can still produce events


def _is_live(experiment_id: uuid.UUID) -> bool | None:
    """Whether the experiment can still produce events. None when it does not exist.

    A cancelled experiment is not finished while one of its trials is still being stopped: that trial's
    last events are part of the stream.
    """
    with session_scope() as session:
        state = session.scalar(select(Experiment.state).where(Experiment.id == experiment_id))
        if state is None or state in LIVE_STATES:
            return None if state is None else True
        active = (
            select(Attempt.id)
            .join(Run, Run.id == Attempt.run_id)
            .where(Run.experiment_id == experiment_id, Attempt.state.in_(ACTIVE_STATES))
        )
        return session.scalar(active.limit(1)) is not None


def _poll(experiment_id: uuid.UUID) -> tuple[bool, str, list[dict[str, Any]]]:
    """(whether more can come, the experiment's state, every event so far).

    Liveness is read first, so an event committed together with the last state change is never missed.
    Every event is read every time: an id handed out before another transaction commits can become
    visible after a higher one, so "everything after the last id" would lose events.
    """
    live = _is_live(experiment_id)
    with session_scope() as session:
        state = session.scalar(select(Experiment.state).where(Experiment.id == experiment_id)) or ""
        events = session.scalars(
            select(AttemptEvent)
            .join(Attempt, Attempt.id == AttemptEvent.attempt_id)
            .join(Run, Run.id == Attempt.run_id)
            .where(Run.experiment_id == experiment_id)
            .order_by(AttemptEvent.id)
        ).all()
        return (
            bool(live),
            state,
            [
                EventOut(
                    id=e.id, attempt_id=e.attempt_id, try_no=e.try_no, event=e.event, at=e.at
                ).model_dump(mode="json")
                for e in events
            ],
        )


async def _stream(experiment_id: uuid.UUID, request: Request) -> AsyncIterator[str]:
    seen: set[int] = set()
    quiet = 0.0
    while True:
        live, state, events = await run_in_threadpool(_poll, experiment_id)
        fresh = [event for event in events if event["id"] not in seen]
        for event in fresh:
            seen.add(event["id"])
            yield f"id: {event['id']}\nevent: lifecycle\ndata: {json.dumps(event)}\n\n"
        if not live:
            yield f"event: end\ndata: {json.dumps({'state': state})}\n\n"
            return
        quiet = 0.0 if fresh else quiet + STREAM_POLL_SECONDS
        if quiet >= STREAM_HEARTBEAT_SECONDS:  # also how a closed connection is noticed
            quiet = 0.0
            yield ": waiting\n\n"
        if await request.is_disconnected():
            return
        await asyncio.sleep(STREAM_POLL_SECONDS)


@router.get("/experiments/{experiment_id}/events", tags=["live"], response_class=StreamingResponse)
async def experiment_events(experiment_id: uuid.UUID, request: Request) -> StreamingResponse:
    """Lifecycle events of an experiment's attempts, as server-sent events.

    Every event so far is sent first, then new ones as the worker relays them. The stream ends with an
    `end` event once the experiment has left its live states and none of its attempts is still pending
    or running. A reconnecting client gets everything again.
    """
    if await run_in_threadpool(_is_live, experiment_id) is None:
        raise HTTPException(404, f"experiment {experiment_id} does not exist")
    return StreamingResponse(
        _stream(experiment_id, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
