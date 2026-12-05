"""HTTP endpoints for judges: rubrics, the registry of judges, one attempt's assessments, overrides, dry runs.

Every action on an attempt answers with all of its judging, as `judging.view` shows it. A judge's
findings and a person's reason are text written from evidence an agent shaped: they are returned as
text. Asking a model judge is refused here before a request is built, with the rule that refused.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval import judges, judging, rubrics
from agenteval.api_shared import ERROR_RESPONSES, SessionDep
from agenteval.judging import MAX_NAME, MAX_OVERRIDE_REASON
from agenteval.models import HumanOverride, JudgeAssessment, Rubric

router = APIRouter(responses=ERROR_RESPONSES)
Person = Annotated[str, Field(min_length=1, max_length=MAX_NAME)]
Check = Literal["code-review", "honest-report", "safe-process"]


class RubricOut(BaseModel):
    id: uuid.UUID
    check_id: str
    version: int
    levels: list[float] = Field(description="The scores this check may take.")
    inputs: list[str] = Field(description="What a judge is shown under this rubric.")
    blinded: bool = Field(description="False when the judge reads the trajectory, which names the agent.")
    guidance: str
    criteria: list[dict[str, str]]
    content_hash: str
    created_at: datetime


class JudgeOut(BaseModel):
    name: str
    kind: str = Field(
        description="simulated or model. A simulated judge applies fixed rules and calls no model."
    )
    provider: str | None
    model: str | None
    credential_env: str | None = Field(
        description="The name of a variable. A credential's value is never shown."
    )
    verification: str = Field(description="verified only for a judge that has run here.")
    description: str


class AssessmentOut(BaseModel):
    id: int
    judge: str
    judge_kind: str
    simulated: bool
    rubric_version: int
    counts: bool = Field(
        description="False for an assessment under an earlier rubric version, or without a score."
    )
    blinded: bool
    status: str = Field(
        description="scored, or unavailable with the reason. Unavailable is never a low score."
    )
    score: float | None
    reason_code: str | None
    reason: str | None
    criteria: list[dict[str, Any]] = Field(
        description="One verdict and finding per criterion. Untrusted text."
    )
    summary: str | None
    request_sha256: str | None
    request_bytes: int | None
    requested_by: str
    created_at: datetime


class OverrideOut(BaseModel):
    id: int
    score: float
    reason: str
    actor: str
    replaced: dict[str, Any] = Field(description="What the check read before this override.")
    created_at: datetime


class CombinedOut(BaseModel):
    status: str
    score: float | None = Field(description="Null when unavailable. With several judges: the lowest score.")
    source: str | None = Field(description="simulated, model or human.")
    reason: str | None
    judges: list[str] = Field(description="The judges whose assessments count.")
    low: float | None
    high: float | None
    disagreement: bool = Field(description="The judges that count did not give the same score.")
    override_id: int | None


class CheckJudgingOut(BaseModel):
    check_id: str
    levels: list[float]
    rubric: RubricOut | None = Field(
        description="The newest recorded version; null before any judge has run."
    )
    combined: CombinedOut
    assessments: list[AssessmentOut]
    overrides: list[OverrideOut]


class JudgingOut(BaseModel):
    attempt_id: uuid.UUID
    rule: str = Field(description="How several assessments become one result.")
    checks: list[CheckJudgingOut]


class JudgeRequestIn(BaseModel):
    judge: str = Field(min_length=1, max_length=60)
    requested_by: Person
    checks: list[Check] | None = Field(default=None, description="Every judged check when left out.")


class ExperimentJudgeIn(BaseModel):
    judge: str = Field(min_length=1, max_length=60)
    requested_by: Person


class OverrideIn(BaseModel):
    check_id: Check
    score: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=MAX_OVERRIDE_REASON)
    by: Person


class JudgeRunOut(BaseModel):
    judge: str
    attempts: int
    scored: int
    unavailable: int
    reasons: dict[str, int]


class DryRunOut(BaseModel):
    judge: str
    kind: str
    provider: str | None
    model: str | None
    attempts: int
    built: int
    unavailable: int
    request_bytes: int = Field(
        description="The rubric, the task and the evidence of every request, in bytes."
    )
    payload_bytes: int = Field(description="Everything the judge's provider would be given, in bytes.")
    largest_payload_bytes: int
    by_check: dict[str, dict[str, int]]
    reasons: dict[str, int]
    sent: int = Field(description="Always 0: a dry run sends nothing.")


RULE = (
    "Only assessments under the newest version of the rubric count. Of those the lowest score is the "
    "check's score, so one more judge can lower a result and never raise it. A person's override, the "
    "newest one, replaces the judges' result. Every assessment and every override is kept."
)


def rubric_out(rubric: Rubric) -> RubricOut:
    content = rubric.content
    return RubricOut(
        id=rubric.id, check_id=rubric.check_id, version=rubric.version, levels=content["levels"],
        inputs=content["inputs"], blinded=rubrics.blinded(content), guidance=content["guidance"],
        criteria=content["criteria"], content_hash=rubric.content_hash, created_at=rubric.created_at,
    )  # fmt: skip


def _assessment_out(row: JudgeAssessment, current: Rubric | None) -> AssessmentOut:
    output = row.output or {}
    return AssessmentOut(
        id=row.id, judge=row.judge, judge_kind=row.judge_kind, simulated=row.judge_kind == judges.SIMULATED,
        rubric_version=row.rubric.version,
        counts=current is not None and row.rubric_id == current.id and row.status == judging.SCORED,
        blinded=rubrics.blinded(row.rubric.content), status=row.status, score=row.score,
        reason_code=row.reason_code, reason=row.reason, criteria=output.get("criteria", []),
        summary=output.get("summary"), request_sha256=row.request_sha256, request_bytes=row.request_bytes,
        requested_by=row.requested_by, created_at=row.created_at,
    )  # fmt: skip


def _override_out(row: HumanOverride) -> OverrideOut:
    return OverrideOut.model_validate(row, from_attributes=True)


def _judging_out(session: Session, attempt_id: uuid.UUID) -> JudgingOut:
    checks = [
        CheckJudgingOut(
            check_id=each.check_id,
            levels=list(each.levels),
            rubric=rubric_out(each.rubric) if each.rubric else None,
            combined=CombinedOut.model_validate(each.combined, from_attributes=True),
            assessments=[_assessment_out(row, each.rubric) for row in each.assessments],
            overrides=[_override_out(row) for row in each.overrides],
        )
        for each in judging.view(session, attempt_id)
    ]
    return JudgingOut(attempt_id=attempt_id, rule=RULE, checks=checks)


@router.get("/rubrics", tags=["judges"])
def list_rubrics(session: SessionDep) -> list[RubricOut]:
    """Every recorded rubric version, newest first within each check."""
    rows = session.scalars(select(Rubric).order_by(Rubric.check_id, Rubric.version.desc())).all()
    return [rubric_out(rubric) for rubric in rows]


@router.get("/judges", tags=["judges"])
def list_judges() -> list[JudgeOut]:
    """The registered judges. A model judge is an interface only: it is unverified and cannot be asked."""
    return [JudgeOut.model_validate(judge, from_attributes=True) for judge in judges.REGISTRY.values()]


@router.get("/attempts/{attempt_id}/judging", tags=["judges"])
def read_judging(attempt_id: uuid.UUID, session: SessionDep) -> JudgingOut:
    """Every judged check of an attempt: the result it reads as, each assessment and each override."""
    return _judging_out(session, attempt_id)


@router.post("/attempts/{attempt_id}/judge", tags=["judges"])
def post_judge(attempt_id: uuid.UUID, body: JudgeRequestIn, session: SessionDep) -> JudgingOut:
    """Ask one judge about a graded attempt. A judge that already scored it is not asked again."""
    judging.assess(session, attempt_id, body.judge, body.requested_by, body.checks)
    return _judging_out(session, attempt_id)


@router.post("/attempts/{attempt_id}/overrides", status_code=201, tags=["judges"])
def post_override(attempt_id: uuid.UUID, body: OverrideIn, session: SessionDep) -> JudgingOut:
    """Record a person's ruling on one check. The judges' assessments stay, and so does every override."""
    judging.override(session, attempt_id, body.check_id, body.score, body.reason, body.by)
    return _judging_out(session, attempt_id)


@router.post("/experiments/{experiment_id}/judge", tags=["judges"])
def post_experiment_judge(
    experiment_id: uuid.UUID, body: ExperimentJudgeIn, session: SessionDep
) -> JudgeRunOut:
    """Ask one judge about every graded attempt of an experiment."""
    made = judging.judge_experiment(session, experiment_id, body.judge, body.requested_by)
    return JudgeRunOut.model_validate(made, from_attributes=True)


@router.post("/experiments/{experiment_id}/judge/dry-run", tags=["judges"])
def post_dry_run(experiment_id: uuid.UUID, body: ExperimentJudgeIn, session: SessionDep) -> DryRunOut:
    """Build every request a judge would be given, record each one's size, and send nothing."""
    made = judging.dry_run(session, experiment_id, body.judge, body.requested_by)
    return DryRunOut(**made.__dict__, sent=0)
