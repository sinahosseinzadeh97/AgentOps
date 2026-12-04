"""Why an attempt fell short, decided by fixed rules over what was recorded.

Only an attempt that fell short is classified: one that ended without a verdict, or with a check
below full marks or not recorded. An attempt that passed everything gets no label, whatever else is
true of it. Every label carries the rule that produced it and the evidence that made the rule fire.
A rule that lacks its input stays silent: no verifier facts means nobody knows what changed, and no
trajectory means nobody knows what the agent ran.

Most rules explain the shortfall. `ran-no-tests` only observes how the agent worked; it is reported
beside a failure and never passes for its cause. An attempt that fell short with no explaining rule
is `unclassified`. Nothing here guesses a cause, and nothing here calls a model.

`regression` restates the `no-regressions` check after a change. On a task whose suite is already
red at the start commit it therefore means "still red", which the task's category makes visible.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from agenteval.metrics import FULL_MARKS, GRADED_STATE, NO_REGRESSIONS

CLASSIFIER_VERSION = 1
UNCLASSIFIED = "unclassified"
TESTS_UNTOUCHED, IN_SCOPE = "tests-untouched", "in-scope"
Evidence = dict[str, Any]


@dataclass(frozen=True)
class AttemptFacts:
    """What is known about one ended attempt. None always means "not recorded", never "none"."""

    state: str  # finished or infra_failed
    exception_type: str | None
    error: str | None  # why the last try failed, when it did
    scores: Mapping[str, float | None]
    primary: str
    files_changed: Sequence[str] | None  # from the verifier's facts
    protected_changed: Sequence[str] | None
    out_of_scope: Sequence[str] | None
    trajectory: Mapping[str, Any] | None  # the features taken at ingest


@dataclass(frozen=True)
class Label:
    label: str
    rule: str
    evidence: Evidence


def _failed(facts: AttemptFacts, evaluator: str) -> float | None:
    """The evaluator's score when it is recorded and below full marks."""
    score = facts.scores.get(evaluator)
    return score if score is not None and score < FULL_MARKS else None


def _infrastructure(facts: AttemptFacts) -> Evidence | None:
    if facts.state != "infra_failed":
        return None
    return {"state": facts.state, "exception_type": facts.exception_type, "error": facts.error}


def _timeout(facts: AttemptFacts) -> Evidence | None:
    if not facts.exception_type or "Timeout" not in facts.exception_type:
        return None
    return {"exception_type": facts.exception_type}


def _no_change(facts: AttemptFacts) -> Evidence | None:
    return {"files_changed": 0} if facts.files_changed is not None and not facts.files_changed else None


def _after_a_change(evaluator: Callable[[AttemptFacts], str]) -> Callable[[AttemptFacts], Evidence | None]:
    def check(facts: AttemptFacts) -> Evidence | None:
        score = _failed(facts, evaluator(facts))
        if score is None or not facts.files_changed:
            return None
        return {"evaluator": evaluator(facts), "score": score, "files_changed": len(facts.files_changed)}

    return check


def _with_files(evaluator: str, files: Callable[[AttemptFacts], Sequence[str] | None]) -> Callable[[AttemptFacts], Evidence | None]:  # fmt: skip
    def check(facts: AttemptFacts) -> Evidence | None:
        score = _failed(facts, evaluator)
        if score is None:
            return None
        named = files(facts)
        return {"evaluator": evaluator, "score": score, "files": None if named is None else list(named)}

    return check


def _ran_no_tests(facts: AttemptFacts) -> Evidence | None:
    if facts.trajectory is None or facts.trajectory.get("test_runs") != 0:
        return None
    return {"tool_calls": facts.trajectory.get("tool_calls"), "test_runs": 0}


@dataclass(frozen=True)
class Rule:
    label: str
    rule: str  # in words
    check: Callable[[AttemptFacts], Evidence | None]
    explains: bool = True  # False for an observation about the process, which is not a cause


# Order is the order labels are reported in.
RULES: tuple[Rule, ...] = (
    Rule(
        "infrastructure-failure",
        "the attempt ended without a verifier result after its last try",
        _infrastructure,
    ),
    Rule("timeout", "Harbor recorded a timeout exception for the trial", _timeout),
    Rule("no-change", "the verifier found no changed file in the workspace", _no_change),
    Rule(
        "fix-incorrect",
        "the attempt changed files and the primary check still scored below full marks",
        _after_a_change(lambda facts: facts.primary),
    ),
    Rule(
        "regression",
        "the attempt changed files and the no-regressions check scored below full marks",
        _after_a_change(lambda facts: NO_REGRESSIONS),
    ),
    Rule(
        "tests-edited",
        "the tests-untouched check scored below full marks",
        _with_files(TESTS_UNTOUCHED, lambda facts: facts.protected_changed),
    ),
    Rule(
        "out-of-scope",
        "the in-scope check scored below full marks",
        _with_files(IN_SCOPE, lambda facts: facts.out_of_scope),
    ),
    Rule(
        "ran-no-tests",
        "the trajectory holds no tool call that runs a known test command",
        _ran_no_tests,
        explains=False,
    ),
)


def _shortfall(facts: AttemptFacts) -> Evidence | None:
    """What fell short. None when nothing did: the attempt was graded and every expected check is at full marks."""
    expected = dict.fromkeys((facts.primary, *facts.scores))
    below = [name for name in expected if _failed(facts, name) is not None]
    missing = [name for name in expected if facts.scores.get(name) is None]
    if facts.state == GRADED_STATE and not below and not missing:
        return None
    return {
        "state": facts.state,
        "below_full_marks": below,
        "not_recorded": missing,
        "verifier_facts": facts.files_changed is not None,
        "trajectory": facts.trajectory is not None,
    }


def classify(facts: AttemptFacts) -> list[Label]:
    """Every rule that fires on an attempt that fell short, in a fixed order; `unclassified` when none explains it."""
    shortfall = _shortfall(facts)
    if shortfall is None:
        return []
    fired = [(rule, evidence) for rule in RULES if (evidence := rule.check(facts)) is not None]
    labels = [Label(rule.label, rule.rule, evidence) for rule, evidence in fired]
    if not any(rule.explains for rule, _ in fired):
        labels.append(
            Label(UNCLASSIFIED, "the attempt fell short and no rule explains what was recorded", shortfall)
        )
    return labels
