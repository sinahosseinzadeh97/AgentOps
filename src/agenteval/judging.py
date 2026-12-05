"""The judge engine: asking a judge, keeping every answer, combining them, and a person's override.

What it holds to (ADR 0013):

- A reply that does not validate, a refusal or an error is an assessment marked unavailable with its
  reason. It is never a score, low or otherwise.
- Every assessment is kept. One judge, at one configuration, has one scored assessment of an attempt
  per rubric version.
- **The combining rule.** Only assessments under the newest version of a check's rubric count. Of
  those, the lowest score is the check's score: a check gets full marks only when every judge gives
  them. So asking one more judge can lower a result and can never raise it, and disagreement is reported
  with its range instead of being averaged away. A person's override, the newest one, replaces the
  judges' result; the assessments and every earlier override stay.
- The combined result is written to `evaluator_result` with where it came from (simulated, model,
  human). The outcomes are computed from that row like any other check, and carry the label.
- A model judge is refused before any request is built: without consent, without approval to spend, and
  in any case because no adapter can send. Only simulated judges assess anything today.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from agenteval import consent, judges, rubrics
from agenteval.config import Settings, get_settings
from agenteval.experiments import ExperimentError, get_experiment
from agenteval.judge_request import Unjudgeable, build, data_classes
from agenteval.judges import MODEL, REFUSAL, SIMULATED, InvalidAnswer, Judge
from agenteval.metrics import GRADED_STATE
from agenteval.models import (
    Attempt,
    EvaluatorResult,
    HumanOverride,
    JudgeAssessment,
    JudgeDryRun,
    Rubric,
    Run,
)
from agenteval.redaction import credential_values, redact_json, redact_text
from agenteval.rubrics import CHECKS

log = logging.getLogger("agenteval.judging")

SCORED, UNAVAILABLE = "scored", "unavailable"
HUMAN = "human"
MAX_REASON = 500  # characters of a judge's own words kept as the reason an assessment is unavailable
MAX_OVERRIDE_REASON, MAX_NAME = 2_000, 80


@dataclass(frozen=True)
class Combined:
    """What one judged check of one attempt reads as, and what that rests on."""

    status: str  # scored or unavailable
    score: float | None
    source: str | None  # simulated, model or human; None when unavailable
    reason: str | None  # why it is unavailable
    judges: tuple[str, ...] = ()  # the judges whose assessments count, in name order
    low: float | None = None  # the lowest and highest of their scores
    high: float | None = None
    disagreement: bool = False
    override_id: int | None = None


@dataclass(frozen=True)
class CheckJudging:
    check_id: str
    levels: tuple[float, ...]
    rubric: Rubric | None  # the newest recorded version; None before any judge has run
    combined: Combined
    assessments: list[JudgeAssessment]
    overrides: list[HumanOverride]


@dataclass(frozen=True)
class JudgeRun:
    """What asking a judge about every ended attempt of an experiment produced."""

    judge: str
    attempts: int
    scored: int = 0
    unavailable: int = 0
    reasons: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class DryRun:
    """Requests that were built and measured, and not sent."""

    judge: str
    kind: str
    provider: str | None
    model: str | None
    attempts: int
    built: int
    unavailable: int
    request_bytes: int
    payload_bytes: int
    largest_payload_bytes: int
    by_check: dict[str, dict[str, int]]
    reasons: dict[str, int]


def combine(
    rubric: Rubric | None, assessments: Sequence[JudgeAssessment], overrides: Sequence[HumanOverride]
) -> Combined:
    """One check's result from its records. A pure function: the same rows always give the same result."""
    current = [a for a in assessments if rubric is not None and a.rubric_id == rubric.id]
    counting = sorted((a for a in current if a.status == SCORED), key=lambda a: a.judge)
    scores = [a.score for a in counting if a.score is not None]
    spread = {
        "judges": tuple(a.judge for a in counting),
        "low": min(scores, default=None),
        "high": max(scores, default=None),
        "disagreement": len(set(scores)) > 1,
    }
    if overrides:
        newest = max(overrides, key=lambda o: o.id)
        return Combined(SCORED, newest.score, HUMAN, None, override_id=newest.id, **spread)
    if counting:
        source = SIMULATED if any(a.judge_kind == SIMULATED for a in counting) else MODEL
        return Combined(SCORED, min(scores), source, None, **spread)
    if current:
        codes = Counter(a.reason_code for a in current)
        why = ", ".join(f"{code} ({count})" for code, count in sorted(codes.items()))
        reason = f"no judge has scored it: every assessment was unavailable: {why}"
    elif assessments:
        reason = "it was assessed under an earlier version of the rubric only"
    else:
        reason = "no judge has assessed it"
    return Combined(UNAVAILABLE, None, None, reason)


def _attempt(session: Session, attempt_id: uuid.UUID, *, lock: bool = False) -> Attempt:
    statement = select(Attempt).where(Attempt.id == attempt_id).options(selectinload(Attempt.artifacts))
    if lock:  # one judging or override of an attempt at a time
        statement = statement.with_for_update().execution_options(populate_existing=True)
    attempt = session.scalars(statement).first()
    if attempt is None:
        raise ExperimentError("not_found", f"attempt {attempt_id} does not exist")
    return attempt


def _ended(session: Session, attempt_id: uuid.UUID) -> Attempt:
    attempt = _attempt(session, attempt_id, lock=True)
    if attempt.state != GRADED_STATE:
        state = attempt.state.replace("_", " ")
        raise ExperimentError(
            "attempt_not_graded", f"the attempt is {state}: only a graded attempt is judged"
        )
    return attempt


def _records(session: Session, attempt_id: uuid.UUID, check_id: str) -> tuple[list[JudgeAssessment], list[HumanOverride]]:  # fmt: skip
    assessments = session.scalars(
        select(JudgeAssessment)
        .where(JudgeAssessment.attempt_id == attempt_id, JudgeAssessment.check_id == check_id)
        .order_by(JudgeAssessment.id)
    ).all()
    overrides = session.scalars(
        select(HumanOverride)
        .where(HumanOverride.attempt_id == attempt_id, HumanOverride.check_id == check_id)
        .order_by(HumanOverride.id)
    ).all()
    return list(assessments), list(overrides)


def settle(session: Session, attempt: Attempt, rubric: Rubric) -> Combined:
    """Write a check's combined result where the outcomes read it. Derived: the records above are the truth."""
    combined = combine(rubric, *_records(session, attempt.id, rubric.check_id))
    session.execute(
        delete(EvaluatorResult).where(
            EvaluatorResult.attempt_id == attempt.id, EvaluatorResult.evaluator_id == rubric.check_id
        )
    )
    if combined.status == SCORED:
        session.add(
            EvaluatorResult(
                attempt_id=attempt.id,
                evaluator_id=rubric.check_id,
                score=combined.score,
                status=SCORED,
                source=combined.source,
            )
        )
    session.flush()
    session.expire(attempt, ["results"])
    return combined


def _wanted(checks: Sequence[str] | None) -> tuple[str, ...]:
    unknown = sorted(set(checks or ()) - set(CHECKS))
    if unknown:
        raise ExperimentError(
            "invalid_request", f"{', '.join(unknown)}: a judged check is one of {', '.join(CHECKS)}"
        )
    return tuple(check for check in CHECKS if not checks or check in checks)


def _person(name: str, what: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= MAX_NAME:
        raise ExperimentError("invalid_request", f"{what} is a name of 1 to {MAX_NAME} characters")
    return name


def clear(session: Session, judge: Judge, wanted: Sequence[Rubric]) -> None:
    """Refuse a judge that would send data away, before any request is built. The code names the rule."""
    if judge.kind != MODEL:
        return
    purpose = f"asking {judge.name}"
    classes = {name for rubric in wanted for name in data_classes(rubric.content)}
    consent.require(session, judge.provider, classes, purpose)
    consent.require_spend(purpose)
    raise ExperimentError(
        "judge_unverified",
        f"{judge.name} is an interface only: it has never run here and has no way to send a request",
    )


def _clean(text: str) -> str:
    """A judge's own words, safe to store: redacted like the evidence they may quote, and bounded."""
    return redact_text(text, credential_values(os.environ))[0][:MAX_REASON]


def _assess(attempt: Attempt, rubric: Rubric, judge: Judge, requested_by: str, settings: Settings) -> JudgeAssessment:  # fmt: skip
    """Ask one judge about one check. Whatever goes wrong becomes an unavailable assessment, never a score."""
    made = {
        "attempt_id": attempt.id, "check_id": rubric.check_id, "rubric_id": rubric.id, "judge": judge.name,
        "judge_kind": judge.kind, "judge_config_hash": judges.config_hash(judge), "requested_by": requested_by,
    }  # fmt: skip

    def unavailable(code: str, reason: str) -> JudgeAssessment:
        return JudgeAssessment(**made, status=UNAVAILABLE, reason_code=code, reason=reason or code)

    try:
        request = build(attempt, rubric, settings)
    except Unjudgeable as problem:
        return unavailable(problem.code, _clean(str(problem)))
    made |= {"request_sha256": request.sha256, "request_bytes": len(request.body)}
    try:
        reply = judge.judge(request)
    # A judge is not this code: whatever it raises is its failure, not a verdict. Its message may quote
    # the evidence, so only the kind of failure is logged and kept, never a traceback.
    except Exception as problem:  # noqa: BLE001
        log.warning("judge %s failed on attempt %s: %s", judge.name, attempt.id, type(problem).__name__)
        return unavailable("judge_error", f"the judge failed: {type(problem).__name__}")
    if reply.kind == REFUSAL:
        return unavailable("refusal", _clean(reply.text) or "the judge declined to answer")
    try:
        answer = judges.parse_answer(reply.text, rubric.content)
    except InvalidAnswer as problem:
        return unavailable("invalid_output", _clean(str(problem)))
    output, _ = redact_json(answer.model_dump(), credential_values(os.environ))
    score = rubrics.score([criterion.verdict for criterion in answer.criteria])
    return JudgeAssessment(**made, status=SCORED, score=score, output=output)


def assess(
    session: Session, attempt_id: uuid.UUID, judge_name: str, requested_by: str,
    checks: Sequence[str] | None = None,
) -> list[JudgeAssessment]:  # fmt: skip
    """Ask one judge about a graded attempt, one assessment per check. The caller owns the transaction.

    A judge that already has a scored assessment under the current rubric is not asked again: its
    assessment is returned as it stands.
    """
    judge, wanted, requested_by = (
        judges.get(judge_name),
        _wanted(checks),
        _person(requested_by, "requested_by"),
    )
    attempt = _ended(session, attempt_id)
    found = rubrics.ensure_rubrics(session)
    clear(session, judge, [found[check] for check in wanted])
    settings, made, identity = get_settings(), [], judges.config_hash(judge)
    for check in wanted:
        rubric = found[check]
        standing = session.scalars(
            select(JudgeAssessment).where(
                JudgeAssessment.attempt_id == attempt.id,
                JudgeAssessment.rubric_id == rubric.id,
                JudgeAssessment.judge == judge.name,
                JudgeAssessment.judge_config_hash == identity,  # other rules or another model: another judge
                JudgeAssessment.status == SCORED,
            )
        ).first()
        if standing is None:
            standing = _assess(attempt, rubric, judge, requested_by, settings)
            session.add(standing)
            session.flush()
            settle(session, attempt, rubric)
        made.append(standing)
    return made


def override(
    session: Session, attempt_id: uuid.UUID, check_id: str, score: float, reason: str, actor: str
) -> HumanOverride:
    """Record a person's ruling on one check. It replaces the judges' result; nothing is removed."""
    (check_id,) = _wanted([check_id])
    actor, reason = _person(actor, "by"), reason.strip()
    if not 1 <= len(reason) <= MAX_OVERRIDE_REASON:
        raise ExperimentError(
            "invalid_override", f"an override states its reason, in at most {MAX_OVERRIDE_REASON} characters"
        )
    if score not in rubrics.LEVELS[check_id]:
        levels = ", ".join(str(level) for level in rubrics.LEVELS[check_id])
        raise ExperimentError("invalid_override", f"{check_id} takes one of the scores {levels}")
    attempt = _ended(session, attempt_id)
    rubric = rubrics.ensure_rubrics(session)[check_id]
    assessments, overrides = _records(session, attempt.id, check_id)
    before = combine(rubric, assessments, overrides)
    row = HumanOverride(
        attempt_id=attempt.id, check_id=check_id, score=score, reason=reason, actor=actor,
        replaced={
            "status": before.status, "score": before.score, "source": before.source, "reason": before.reason,
            "judges": list(before.judges), "disagreement": before.disagreement,
            "assessment_ids": [assessment.id for assessment in assessments],
            "override_id": before.override_id,
        },
    )  # fmt: skip
    session.add(row)
    session.flush()
    settle(session, attempt, rubric)
    return row


def view(session: Session, attempt_id: uuid.UUID) -> list[CheckJudging]:
    """Every judged check of an attempt with all of its records. Reads only."""
    attempt = _attempt(session, attempt_id)
    newest = rubrics.newest(session)
    shown = []
    for check in CHECKS:
        assessments, overrides = _records(session, attempt.id, check)
        rubric = newest.get(check)
        shown.append(
            CheckJudging(
                check,
                rubrics.LEVELS[check],
                rubric,
                combine(rubric, assessments, overrides),
                assessments,
                overrides,
            )
        )
    return shown


def _graded_attempts(session: Session, experiment_id: uuid.UUID) -> list[Attempt]:
    get_experiment(session, experiment_id)  # not_found when it does not exist
    return list(
        session.scalars(
            select(Attempt)
            .join(Run, Run.id == Attempt.run_id)
            .where(Run.experiment_id == experiment_id, Attempt.state == GRADED_STATE)
            .options(selectinload(Attempt.artifacts))
            .order_by(Attempt.id)
        ).all()
    )


def judge_experiment(
    session: Session, experiment_id: uuid.UUID, judge_name: str, requested_by: str
) -> JudgeRun:
    """Ask one judge about every graded attempt of an experiment."""
    judge = judges.get(judge_name)
    clear(session, judge, list(rubrics.ensure_rubrics(session).values()))
    attempts = _graded_attempts(session, experiment_id)
    made = [a for attempt in attempts for a in assess(session, attempt.id, judge.name, requested_by)]
    reasons = Counter(a.reason_code for a in made if a.status == UNAVAILABLE)
    scored = sum(1 for a in made if a.status == SCORED)
    return JudgeRun(judge.name, len(attempts), scored, len(made) - scored, dict(sorted(reasons.items())))


def dry_run(session: Session, experiment_id: uuid.UUID, judge_name: str, requested_by: str) -> DryRun:
    """Build every request this judge would be given for an experiment, record its size, and send nothing.

    No consent is asked for: the requests stay on this machine, and only their sizes and hashes are kept.
    """
    judge, requested_by = judges.get(judge_name), _person(requested_by, "requested_by")
    found, settings = rubrics.ensure_rubrics(session), get_settings()
    attempts = _graded_attempts(session, experiment_id)
    by_check = {check: {"built": 0, "unavailable": 0, "payload_bytes": 0} for check in CHECKS}
    reasons: Counter[str] = Counter()
    request_bytes = largest = 0
    for attempt in attempts:
        for check in CHECKS:
            rubric = found[check]
            row = {"attempt_id": attempt.id, "check_id": check, "rubric_id": rubric.id, "judge": judge.name,
                   "requested_by": requested_by}  # fmt: skip
            try:
                request = build(attempt, rubric, settings)
            except Unjudgeable as problem:
                session.add(JudgeDryRun(**row, status=UNAVAILABLE, reason=_clean(str(problem))))
                by_check[check]["unavailable"] += 1
                reasons[problem.code] += 1
                continue
            size = len(judge.payload(request))
            session.add(
                JudgeDryRun(
                    **row,
                    status="built",
                    request_sha256=request.sha256,
                    request_bytes=len(request.body),
                    payload_bytes=size,
                )
            )
            by_check[check]["built"] += 1
            by_check[check]["payload_bytes"] += size
            request_bytes, largest = request_bytes + len(request.body), max(largest, size)
    session.flush()
    built = sum(each["built"] for each in by_check.values())
    return DryRun(
        judge=judge.name, kind=judge.kind, provider=judge.provider, model=judge.model, attempts=len(attempts),
        built=built, unavailable=sum(each["unavailable"] for each in by_check.values()),
        request_bytes=request_bytes, payload_bytes=sum(each["payload_bytes"] for each in by_check.values()),
        largest_payload_bytes=largest, by_check=by_check, reasons=dict(sorted(reasons.items())),
    )  # fmt: skip
