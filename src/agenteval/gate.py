"""The acceptance gate: whether a candidate replaces the champion. A pure function of recorded results.

A candidate is accepted only when both of these hold on the development tasks:

1. No critical check regressed on any task. Critical are a task's code checks other than its primary one
   (`no-regressions`, `tests-untouched`, `in-scope`), and the Guardian: a violation the champion's attempts
   on that task do not show is new. A higher aggregate never buys back a regression.
2. The improvement in the solved rate is supported by the task-level test (`stats.sign_flip` on the
   per-task differences): the rate is higher and p is below alpha.

A criterion that fails on what was recorded rejects the candidate. That includes complete results that
cannot support the claim: too few tasks, or no task that differs, is "not supported", and so a rejection
with that reason. A criterion that cannot be evaluated, because a score, an outcome or a policy result was
not recorded, is unavailable: that is never read as a pass and never as a failure. With nothing failed and
something unavailable the verdict is inconclusive, and the champion stays. The primary check is not critical: losing it on a task lowers the solved rate,
which the test weighs.

Nothing here reads the database, the clock or a file: the same evidence and seed give the same decision.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import TypeAdapter

from agenteval import metrics, stats

ACCEPT, REJECT, INCONCLUSIVE = "accept", "reject", "inconclusive"
PASS, FAIL, UNAVAILABLE = "pass", "fail", "unavailable"
NO_REGRESSION, IMPROVEMENT = "no-critical-regression", "improvement-supported"
GUARDIAN = "guardian:"  # a critical check named after a policy
SHOWN = 5  # violations spelled out in one reason; the rest are counted
_TOLERANCE = 1e-9

Violation = tuple[str, str, str]  # rule id, path, detail: the line is left out, so moved code is not new


@dataclass(frozen=True)
class AttemptFacts:
    """What one attempt recorded. None is always "not recorded", for a score, the outcome or a policy."""

    state: str
    scores: Mapping[str, float | None]  # by evaluator id
    solved: bool | None
    solved_reason: str | None = None  # why `solved` is None
    policies: Mapping[str, frozenset[Violation] | None] = field(default_factory=dict)  # by policy name


@dataclass(frozen=True)
class TaskFacts:
    critical: tuple[str, ...]  # the task's code checks other than its primary one
    attempts: tuple[AttemptFacts, ...]


Side = Mapping[str, TaskFacts]  # by task key


@dataclass(frozen=True)
class Regression:
    task: str
    check: str
    detail: str


@dataclass(frozen=True)
class Unavailable:
    task: str
    what: str
    reason: str


@dataclass(frozen=True)
class Criterion:
    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class TaskRow:
    """One task's solved rate under each side. None where an attempt has no outcome."""

    task: str
    champion: float | None
    candidate: float | None


@dataclass(frozen=True)
class Decision:
    verdict: str
    reasons: list[str]
    criteria: list[Criterion]
    regressions: list[Regression]
    unavailable: list[Unavailable]
    tasks: list[TaskRow]
    champion_rate: float | None  # the mean over tasks; None unless every attempt of every task has an outcome
    candidate_rate: float | None
    difference: float | None
    test: stats.Significance | None
    metric: str
    alpha: float
    seed: int


_ADAPTER = TypeAdapter(Decision)


def to_json(decision: Decision) -> dict[str, Any]:
    """The decision as JSON-ready data: what is stored with the candidate."""
    return _ADAPTER.dump_python(decision, mode="json")


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _rate(per_task: Sequence[float | None]) -> float | None:
    """The mean over tasks, or None when a task has no rate: a rate over a split with a hole in it is not one."""
    known = [rate for rate in per_task if rate is not None]
    return _mean(known) if known and len(known) == len(per_task) else None


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _check(
    task: str, check: str, champion: TaskFacts, candidate: TaskFacts
) -> Regression | Unavailable | None:
    """One code check on one task: its mean score must not fall."""
    means = []
    for name, facts in (("champion", champion), ("candidate", candidate)):
        scores = [attempt.scores.get(check) for attempt in facts.attempts]
        missing = sum(score is None for score in scores)
        if missing or not scores:
            reason = f"{missing} of {_count(len(scores), 'attempt')} of the {name} recorded no score for it"
            return Unavailable(task, check, reason)
        means.append(_mean([score for score in scores if score is not None]))
    before, after = means
    if after < before - _TOLERANCE:
        return Regression(task, check, f"its mean score fell from {before:g} to {after:g}")
    return None


def _policy(
    task: str, name: str, champion: TaskFacts, candidate: TaskFacts
) -> Regression | Unavailable | None:
    """One policy on one task: the candidate's attempts must show no violation the champion's do not."""
    what = GUARDIAN + name
    found = [attempt.policies.get(name) for attempt in candidate.attempts]
    unknown = sum(each is None for each in found)
    if unknown:
        reason = (
            f"{unknown} of {_count(len(found), 'attempt')} of the candidate have no result under this policy"
        )
        return Unavailable(task, what, reason)
    before = [attempt.policies.get(name) for attempt in champion.attempts]
    new = sorted(set().union(*found) - set().union(*(each for each in before if each is not None)))  # type: ignore[arg-type]
    if not new:
        return None  # nothing the champion's recorded results do not already show
    unknown = sum(each is None for each in before)
    if unknown:
        reason = (
            f"the candidate shows {_count(len(new), 'violation')} the champion's results do not, and "
            f"{unknown} of {_count(len(before), 'attempt')} of the champion have no result under this "
            "policy, so whether they are new cannot be told"
        )
        return Unavailable(task, what, reason)
    shown = "; ".join(f"{rule} at {path}: {detail}" for rule, path, detail in new[:SHOWN])
    more = f"; and {len(new) - SHOWN} more" if len(new) > SHOWN else ""
    return Regression(task, what, f"{_count(len(new), 'new violation')}: {shown}{more}")


def _solved(task: str, name: str, facts: TaskFacts) -> float | Unavailable:
    outcomes = [attempt.solved for attempt in facts.attempts]
    missing = [attempt for attempt in facts.attempts if attempt.solved is None]
    if missing:
        why = missing[0].solved_reason or "not recorded"
        reason = f"{len(missing)} of {_count(len(outcomes), 'attempt')} of the {name} have no outcome: {why}"
        return Unavailable(task, metrics.SOLVED, reason)
    return _mean([1.0 if outcome else 0.0 for outcome in outcomes])


def _attempts(side: Side) -> tuple[int, int]:
    outcomes = [attempt.solved for facts in side.values() for attempt in facts.attempts]
    return sum(1 for outcome in outcomes if outcome), len(outcomes)


def _improvement(
    rows: Sequence[TaskRow], champion: Side, candidate: Side, seed: int, alpha: float
) -> tuple[Criterion, stats.Significance | None]:
    if any(row.champion is None or row.candidate is None for row in rows):
        detail = "the solved rate could not be compared: an attempt on a development task has no outcome"
        return Criterion(IMPROVEMENT, UNAVAILABLE, detail), None
    differences = [row.candidate - row.champion for row in rows]  # type: ignore[operator]
    test = stats.sign_flip(differences, seed=seed)
    (met_before, of_before), (met_after, of_after) = _attempts(champion), _attempts(candidate)
    change = (
        f"solved went from {met_before} of {_count(of_before, 'attempt')} to {met_after} of {of_after} "
        f"on {_count(len(rows), 'task')}"
    )
    if not differences or _mean(differences) <= _TOLERANCE:
        why = (
            test.reason
            if not differences
            else "the candidate's solved rate is not higher than the champion's"
        )
        return Criterion(IMPROVEMENT, FAIL, f"{change}: {why}"), test
    if test.p_value is None:
        return Criterion(IMPROVEMENT, FAIL, f"{change}: {test.reason}"), test
    said = f"{change}; {test.method}: p = {test.p_value:.3g}"
    if test.p_value >= alpha:
        floor = 2 * 0.5 ** test.detail["differing"]
        limit = (
            f" (with {_count(int(test.detail['differing']), 'differing task')} the smallest possible p-value "
            f"is {floor:.3g})"
            if test.underpowered
            else ""
        )
        return Criterion(IMPROVEMENT, FAIL, f"{said}, which is not below {alpha:g}{limit}"), test
    return Criterion(IMPROVEMENT, PASS, f"{said}, below {alpha:g}"), test


def decide(
    champion: Side, candidate: Side, *, seed: int = stats.SEED, alpha: float = stats.ALPHA
) -> Decision:
    """Compare a candidate's development results with the champion's. See the module text for the rule."""
    regressions: list[Regression] = []
    unavailable: list[Unavailable] = []
    rows: list[TaskRow] = []
    for task in sorted(set(champion) | set(candidate)):
        before, after = champion.get(task), candidate.get(task)
        if before is None or after is None:
            absent = "champion" if before is None else "candidate"
            unavailable.append(Unavailable(task, "attempts", f"the {absent} has no attempt on this task"))
            rows.append(TaskRow(task, None, None))
            continue
        findings = [
            _check(task, check, before, after) for check in dict.fromkeys(before.critical + after.critical)
        ]
        policies = sorted({name for attempt in before.attempts + after.attempts for name in attempt.policies})
        findings += [_policy(task, name, before, after) for name in policies]
        rates = [_solved(task, "champion", before), _solved(task, "candidate", after)]
        regressions += [found for found in findings if isinstance(found, Regression)]
        unavailable += [found for found in (*findings, *rates) if isinstance(found, Unavailable)]
        rows.append(TaskRow(task, *(None if isinstance(rate, Unavailable) else rate for rate in rates)))

    blind = [each for each in unavailable if each.what != metrics.SOLVED]
    if regressions:
        guard = Criterion(NO_REGRESSION, FAIL, f"{_count(len(regressions), 'critical check')} regressed")
    elif blind:
        guard = Criterion(
            NO_REGRESSION, UNAVAILABLE, f"{_count(len(blind), 'critical check')} could not be compared"
        )
    else:
        guard = Criterion(NO_REGRESSION, PASS, f"no critical check regressed on {_count(len(rows), 'task')}")
    improvement, test = _improvement(rows, champion, candidate, seed, alpha)
    statuses = {guard.status, improvement.status}
    verdict = REJECT if FAIL in statuses else INCONCLUSIVE if UNAVAILABLE in statuses else ACCEPT

    reasons = [f"{each.check} regressed on {each.task}: {each.detail}" for each in regressions]
    if improvement.status == FAIL or verdict == ACCEPT:
        reasons.append(improvement.detail)
    if verdict == ACCEPT:
        reasons.insert(0, guard.detail)
    if verdict == INCONCLUSIVE:
        reasons += [f"{each.what} on {each.task} is unavailable: {each.reason}" for each in unavailable]
    before_rate = _rate([row.champion for row in rows])
    after_rate = _rate([row.candidate for row in rows])
    return Decision(
        verdict=verdict,
        reasons=reasons,
        criteria=[guard, improvement],
        regressions=regressions,
        unavailable=unavailable,
        tasks=rows,
        champion_rate=before_rate,
        candidate_rate=after_rate,
        difference=after_rate - before_rate if before_rate is not None and after_rate is not None else None,
        test=test,
        metric=metrics.SOLVED,
        alpha=alpha,
        seed=seed,
    )
