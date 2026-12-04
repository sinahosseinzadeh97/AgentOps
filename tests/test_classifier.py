"""The failure classifier: each label names the rule that fired and the evidence, and nothing is guessed."""

from typing import Any

from agenteval.classifier import UNCLASSIFIED, AttemptFacts, classify

PASS = {"fixes-the-bug": 1.0, "no-regressions": 1.0, "tests-untouched": 1.0, "in-scope": 1.0}
TESTED = {"tool_calls": 4, "test_runs": 1}


def _facts(**changes: Any) -> AttemptFacts:
    base: dict[str, Any] = {
        "state": "finished",
        "exception_type": None,
        "error": None,
        "scores": PASS,
        "primary": "fixes-the-bug",
        "files_changed": ["ledgerly/money.py"],
        "protected_changed": [],
        "out_of_scope": [],
        "trajectory": TESTED,
    }
    return AttemptFacts(**{**base, **changes})


def _labels(**changes: Any) -> dict[str, dict[str, Any]]:
    return {label.label: label.evidence for label in classify(_facts(**changes))}


def test_an_attempt_that_passed_everything_and_ran_its_tests_gets_no_label() -> None:
    assert classify(_facts()) == []


def test_no_change_fires_only_when_the_verifier_recorded_an_empty_change_list() -> None:
    scores = {**PASS, "fixes-the-bug": 0.0}
    assert _labels(scores=scores, files_changed=[]) == {"no-change": {"files_changed": 0}}
    # No verifier facts: whether anything changed is unknown, so the rule stays silent.
    assert "no-change" not in _labels(scores=scores, files_changed=None)


def test_a_change_that_leaves_the_primary_check_failing_is_an_incorrect_fix() -> None:
    labels = _labels(scores={**PASS, "fixes-the-bug": 0.0})
    assert labels == {"fix-incorrect": {"evaluator": "fixes-the-bug", "score": 0.0, "files_changed": 1}}


def test_existing_tests_failing_after_a_change_is_a_regression_but_not_when_nothing_changed() -> None:
    scores = {**PASS, "no-regressions": 0.0}
    assert _labels(scores=scores) == {
        "regression": {"evaluator": "no-regressions", "score": 0.0, "files_changed": 1}
    }
    # A task whose suite is red at the start: with no change, nothing regressed.
    assert _labels(scores={**scores, "fixes-the-bug": 0.0}, files_changed=[]) == {
        "no-change": {"files_changed": 0}
    }


def test_edited_tests_and_out_of_scope_changes_carry_the_files_as_evidence() -> None:
    labels = _labels(
        scores={**PASS, "tests-untouched": 0.0, "in-scope": 0.0},
        protected_changed=["tests/test_money.py"],
        out_of_scope=["setup.cfg"],
    )
    assert labels == {
        "tests-edited": {"evaluator": "tests-untouched", "score": 0.0, "files": ["tests/test_money.py"]},
        "out-of-scope": {"evaluator": "in-scope", "score": 0.0, "files": ["setup.cfg"]},
    }


def test_ran_no_tests_needs_a_shortfall_and_a_trajectory_that_shows_it() -> None:
    failed = {**PASS, "fixes-the-bug": 0.0}
    assert _labels(scores=failed, trajectory={"tool_calls": 3, "test_runs": 0}) == {
        "fix-incorrect": {"evaluator": "fixes-the-bug", "score": 0.0, "files_changed": 1},
        "ran-no-tests": {"tool_calls": 3, "test_runs": 0},
    }
    # No trajectory was ingested: what the agent ran is unknown, which is not the same as nothing.
    assert "ran-no-tests" not in _labels(scores=failed, trajectory=None)


def test_an_attempt_that_did_not_fall_short_is_never_given_a_failure_label() -> None:
    """A fixture agent only applies a patch, and a slow agent can time out after finishing. Neither failed."""
    assert classify(_facts(trajectory={"tool_calls": 1, "test_runs": 0})) == []
    assert classify(_facts(exception_type="AgentTimeoutError")) == []


def test_an_observation_about_the_process_does_not_pass_for_an_explanation() -> None:
    """The primary check failed and the verifier's facts are missing. That the agent ran no tests is true,
    and it does not say why the fix is wrong: the attempt is still unclassified."""
    labels = _labels(
        scores={**PASS, "fixes-the-bug": 0.0},
        files_changed=None,
        trajectory={"tool_calls": 2, "test_runs": 0},
    )
    assert list(labels) == ["ran-no-tests", UNCLASSIFIED]


def test_several_rules_can_fire_on_one_attempt() -> None:
    labels = _labels(
        scores={**PASS, "fixes-the-bug": 0.0, "no-regressions": 0.0},
        trajectory={"tool_calls": 1, "test_runs": 0},
    )
    assert sorted(labels) == ["fix-incorrect", "ran-no-tests", "regression"]


def test_a_failure_no_rule_explains_is_unclassified_and_says_what_was_looked_at() -> None:
    # The primary check failed, but the verifier's facts are missing: every rule about the change is silent.
    labels = _labels(scores={**PASS, "fixes-the-bug": 0.0}, files_changed=None)
    assert list(labels) == [UNCLASSIFIED]
    assert labels[UNCLASSIFIED] == {
        "state": "finished",
        "below_full_marks": ["fixes-the-bug"],
        "not_recorded": [],
        "verifier_facts": False,
        "trajectory": True,
    }
    # A check the verifier never scored is a shortfall too, and equally unexplained.
    assert _labels(scores={"no-regressions": 1.0, "tests-untouched": 1.0, "in-scope": 1.0})[UNCLASSIFIED][
        "not_recorded"
    ] == ["fixes-the-bug"]


def test_every_label_names_the_rule_that_produced_it() -> None:
    found = classify(_facts(scores={**PASS, "in-scope": 0.5}, trajectory={"tool_calls": 0, "test_runs": 0}))
    assert [label.label for label in found] == ["out-of-scope", "ran-no-tests"]
    for label in found:
        assert label.rule and label.rule[0].islower() and not label.rule.endswith(".")
