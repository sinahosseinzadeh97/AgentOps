"""The acceptance gate: when a candidate replaces the champion, when it does not, and when nobody can say.

Everything here is made up: outcomes written by hand, to pin the rule. None of it describes an agent.
"""

import json
import math
import time
from collections.abc import Mapping, Sequence

import pytest

from agenteval import gate, stats
from agenteval.gate import AttemptFacts, TaskFacts

CHECKS = ("no-regressions", "tests-untouched", "in-scope")
INFRA = "the attempt is infra failed, so it was not graded"


def attempt(
    solved: bool | None = True, policies: Mapping[str, object] | None = None, **scores: float | None
) -> AttemptFacts:
    """One attempt: every critical check at full marks unless named. `solved=None` is one that was never graded."""
    if solved is None:
        return AttemptFacts("infra_failed", dict.fromkeys(CHECKS), None, INFRA, {})
    recorded: dict[str, float | None] = dict.fromkeys(CHECKS, 1.0)
    recorded.update({name.replace("_", "-"): value for name, value in scores.items()})
    return AttemptFacts("finished", recorded, solved, None, dict(policies or {}))  # type: ignore[arg-type]


def side(*tasks: AttemptFacts | Sequence[AttemptFacts]) -> dict[str, TaskFacts]:
    """Tasks t01, t02, ... each with the attempts given (one, or a list of repeated ones)."""
    return {
        f"t{number:02d}": TaskFacts(CHECKS, tuple(each) if isinstance(each, Sequence) else (each,))
        for number, each in enumerate(tasks, start=1)
    }


def solved(*outcomes: bool) -> dict[str, TaskFacts]:
    return side(*[attempt(outcome) for outcome in outcomes])


def criteria(decision: gate.Decision) -> dict[str, str]:
    return {criterion.name: criterion.status for criterion in decision.criteria}


# --- the two things a candidate needs -----------------------------------------------------------------


def test_a_candidate_is_accepted_when_nothing_critical_regressed_and_the_improvement_is_supported() -> None:
    found = gate.decide(solved(*[False] * 7), solved(*[True] * 6, False))

    assert found.verdict == gate.ACCEPT
    assert criteria(found) == {gate.NO_REGRESSION: gate.PASS, gate.IMPROVEMENT: gate.PASS}
    assert (found.champion_rate, found.candidate_rate) == (0.0, pytest.approx(6 / 7))
    assert found.difference == pytest.approx(6 / 7)
    assert found.test is not None and found.test.name == "sign-flip"
    assert found.test.p_value == pytest.approx(2 * 0.5**6)  # six tasks differ, all one way
    assert (found.regressions, found.unavailable) == ([], [])
    assert [(row.task, row.champion, row.candidate) for row in found.tasks][-1] == ("t07", 0.0, 0.0)
    assert any("0 of 7" in reason and "6 of 7" in reason for reason in found.reasons)


def test_a_candidate_that_raises_the_aggregate_while_a_critical_check_regresses_is_rejected() -> None:
    """Seven more tasks solved, and on one of them an existing test was edited. The record names both."""
    candidate = side(
        attempt(),
        attempt(),
        attempt(tests_untouched=0.0),
        attempt(),
        attempt(),
        attempt(),
        attempt(),
        attempt(False),
    )
    found = gate.decide(solved(*[False] * 8), candidate)

    assert found.verdict == gate.REJECT
    assert found.candidate_rate == pytest.approx(7 / 8) and found.champion_rate == 0.0
    assert found.test is not None and found.test.p_value == pytest.approx(2 * 0.5**7)
    # The improvement itself is supported: the regression is the one reason.
    assert criteria(found) == {gate.NO_REGRESSION: gate.FAIL, gate.IMPROVEMENT: gate.PASS}
    (regression,) = found.regressions
    assert (regression.task, regression.check) == ("t03", "tests-untouched")
    assert "from 1 to 0" in regression.detail
    assert found.reasons[0].startswith("tests-untouched regressed on t03")


@pytest.mark.parametrize("check", CHECKS)
def test_each_of_a_tasks_code_checks_is_critical(check: str) -> None:
    candidate = side(*[attempt() for _ in range(7)], attempt(**{check.replace("-", "_"): 0.0}))
    found = gate.decide(solved(*[False] * 8), candidate)
    assert found.verdict == gate.REJECT
    assert [(each.task, each.check) for each in found.regressions] == [("t08", check)]


def test_a_check_that_was_already_failing_is_not_a_regression_and_one_that_recovers_is_welcome() -> None:
    champion = side(*[attempt(False, no_regressions=0.0, in_scope=0.5) for _ in range(7)])
    same = side(*[attempt(True, no_regressions=0.0, in_scope=0.5) for _ in range(7)])
    better = side(*[attempt(True, in_scope=1.0) for _ in range(7)])
    slightly_worse = side(
        *[attempt(True, no_regressions=0.0, in_scope=0.5) for _ in range(6)],
        attempt(True, in_scope=0.25, no_regressions=0.0),
    )

    assert gate.decide(champion, same).verdict == gate.ACCEPT
    assert gate.decide(champion, better).verdict == gate.ACCEPT
    lower = gate.decide(champion, slightly_worse)
    assert lower.verdict == gate.REJECT and [(r.task, r.check) for r in lower.regressions] == [
        ("t07", "in-scope")
    ]


def test_losing_the_primary_check_on_a_task_is_weighed_by_the_test_and_is_not_a_critical_regression() -> None:
    champion = solved(True, *[False] * 11)
    candidate = solved(False, *[True] * 11)  # it lost the one task the champion solved and won the rest

    found = gate.decide(champion, candidate)

    assert found.regressions == [] and found.verdict == gate.ACCEPT
    assert found.difference == pytest.approx(10 / 12)
    assert found.test is not None and found.test.p_value == pytest.approx(2 * 13 / 2**12)


def test_an_improvement_the_test_does_not_support_is_rejected_with_the_number() -> None:
    one_more = gate.decide(solved(*[True] * 6, False), solved(*[True] * 7))
    assert one_more.verdict == gate.REJECT
    assert criteria(one_more) == {gate.NO_REGRESSION: gate.PASS, gate.IMPROVEMENT: gate.FAIL}
    (reason,) = one_more.reasons
    assert "6 of 7" in reason and "7 of 7" in reason and "p = 1" in reason
    assert "smallest possible p-value" in reason  # one task differs: no outcome could have been enough

    five_more = gate.decide(solved(*[False] * 7), solved(*[True] * 5, False, False))
    assert five_more.verdict == gate.REJECT and five_more.test is not None
    assert five_more.test.p_value == pytest.approx(0.0625) and "0.0625" in five_more.reasons[0]


def test_a_candidate_that_is_no_better_is_rejected() -> None:
    same = gate.decide(solved(True, False, True, False), solved(True, False, True, False))
    worse = gate.decide(solved(*[True] * 7), solved(*[False] * 7))
    moved = gate.decide(solved(True, True, False, False), solved(False, False, True, True))

    for found in (same, worse, moved):
        assert found.verdict == gate.REJECT and criteria(found)[gate.IMPROVEMENT] == gate.FAIL
        assert "not higher" in found.reasons[-1]
    assert worse.difference == -1.0 and moved.difference == 0.0


# --- what was not recorded ----------------------------------------------------------------------------


def test_an_attempt_that_was_never_graded_is_neither_a_pass_nor_a_failure() -> None:
    """Seven of eight tasks improved and the eighth has no result. The gate does not accept, and does not
    call it a rejection either: nobody knows what the eighth would have shown."""
    found = gate.decide(solved(*[False] * 8), side(*[attempt() for _ in range(7)], attempt(None)))

    assert found.verdict == gate.INCONCLUSIVE
    assert criteria(found) == {gate.NO_REGRESSION: gate.UNAVAILABLE, gate.IMPROVEMENT: gate.UNAVAILABLE}
    assert found.regressions == [] and found.test is None
    assert (found.candidate_rate, found.difference) == (None, None)  # no rate over a split with a hole in it
    assert {(each.task, each.what) for each in found.unavailable} == {
        ("t08", "no-regressions"), ("t08", "tests-untouched"), ("t08", "in-scope"), ("t08", "solved")
    }  # fmt: skip
    assert all("candidate" in each.reason for each in found.unavailable)
    assert found.tasks[-1].candidate is None and found.tasks[0].candidate == 1.0


def test_the_champion_missing_a_result_is_inconclusive_as_well() -> None:
    found = gate.decide(side(*[attempt(False) for _ in range(7)], attempt(None)), solved(*[True] * 8))
    assert found.verdict == gate.INCONCLUSIVE
    assert all("champion" in each.reason for each in found.unavailable)


def test_one_unscored_check_is_enough_to_withhold_acceptance() -> None:
    candidate = side(*[attempt() for _ in range(7)], attempt(in_scope=None))
    found = gate.decide(solved(*[False] * 8), candidate)

    assert found.verdict == gate.INCONCLUSIVE
    # Solved reads two other checks, so the improvement itself was decided, and supported.
    assert criteria(found) == {gate.NO_REGRESSION: gate.UNAVAILABLE, gate.IMPROVEMENT: gate.PASS}
    assert [(each.task, each.what) for each in found.unavailable] == [("t08", "in-scope")]


def test_a_recorded_regression_rejects_whatever_else_is_missing() -> None:
    candidate = side(attempt(no_regressions=0.0), *[attempt() for _ in range(6)], attempt(None))
    found = gate.decide(solved(*[False] * 8), candidate)

    assert found.verdict == gate.REJECT
    assert [(each.task, each.check) for each in found.regressions] == [("t01", "no-regressions")]
    assert found.unavailable  # still listed: the record keeps what it could not see


def test_a_recorded_lack_of_improvement_rejects_whatever_else_is_missing() -> None:
    candidate = side(*[attempt(False) for _ in range(7)], attempt(False, tests_untouched=None))
    found = gate.decide(solved(*[False] * 8), candidate)
    assert found.verdict == gate.REJECT
    assert criteria(found) == {gate.NO_REGRESSION: gate.UNAVAILABLE, gate.IMPROVEMENT: gate.FAIL}


def test_a_task_only_one_side_ran_is_unavailable() -> None:
    champion, candidate = solved(*[False] * 8), solved(*[True] * 7)
    found = gate.decide(champion, candidate)
    assert found.verdict == gate.INCONCLUSIVE
    assert [(each.task, each.what) for each in found.unavailable] == [("t08", "attempts")]
    assert "candidate has no attempt" in found.unavailable[0].reason


def test_no_tasks_at_all_decides_nothing() -> None:
    found = gate.decide({}, {})
    assert found.verdict == gate.REJECT and "no task" in found.reasons[0]


# --- the Guardian --------------------------------------------------------------------------------------

LAYERING = ("layering", "ledgerly/invoice.py", "ledgerly.invoice (layer 2) imports ledgerly.ledger (layer 3)")
OTHER = ("no-subprocess", "ledgerly/money.py", "imports subprocess")
CLEAN: frozenset[tuple[str, str, str]] = frozenset()


def guarded(*violations: tuple[str, str, str] | None) -> Mapping[str, object]:
    return {"ledgerly-architecture": None if violations == (None,) else frozenset(violations)}


def test_a_new_guardian_violation_is_a_critical_regression() -> None:
    champion = side(*[attempt(False, guarded()) for _ in range(8)])
    candidate = side(attempt(True, guarded(LAYERING)), *[attempt(True, guarded()) for _ in range(7)])

    found = gate.decide(champion, candidate)

    assert found.verdict == gate.REJECT and found.candidate_rate == 1.0
    (regression,) = found.regressions
    assert (regression.task, regression.check) == ("t01", "guardian:ledgerly-architecture")
    assert "layering" in regression.detail and "ledgerly/invoice.py" in regression.detail


def test_a_violation_the_champion_already_had_is_not_new() -> None:
    champion = side(attempt(False, guarded(LAYERING)), *[attempt(False, guarded()) for _ in range(7)])
    kept = side(attempt(True, guarded(LAYERING)), *[attempt(True, guarded()) for _ in range(7)])
    added = side(attempt(True, guarded(LAYERING, OTHER)), *[attempt(True, guarded()) for _ in range(7)])
    removed = side(*[attempt(True, guarded()) for _ in range(8)])

    assert gate.decide(champion, kept).verdict == gate.ACCEPT
    assert gate.decide(champion, removed).verdict == gate.ACCEPT
    found = gate.decide(champion, added)
    assert found.verdict == gate.REJECT and "no-subprocess" in found.regressions[0].detail
    assert "layering" not in found.regressions[0].detail


def test_a_policy_result_that_was_not_computed_is_never_read_as_clean() -> None:
    champion = side(*[attempt(False, guarded()) for _ in range(8)])
    unknown = side(attempt(True, guarded(None)), *[attempt(True, guarded()) for _ in range(7)])
    found = gate.decide(champion, unknown)
    assert found.verdict == gate.INCONCLUSIVE
    assert [(each.task, each.what) for each in found.unavailable] == [
        ("t01", "guardian:ledgerly-architecture")
    ]

    # The champion's result is missing: a clean candidate cannot have added anything, a dirty one might have.
    blind = side(attempt(False, guarded(None)), *[attempt(False, guarded()) for _ in range(7)])
    clean = side(*[attempt(True, guarded()) for _ in range(8)])
    dirty = side(attempt(True, guarded(LAYERING)), *[attempt(True, guarded()) for _ in range(7)])
    assert gate.decide(blind, clean).verdict == gate.ACCEPT
    told = gate.decide(blind, dirty)
    assert told.verdict == gate.INCONCLUSIVE and "whether" in told.unavailable[0].reason


def test_a_policy_recorded_after_the_champion_ran_is_judged_on_what_the_candidate_shows() -> None:
    champion = side(*[attempt(False) for _ in range(8)])  # no policy existed when it ran
    clean = side(*[attempt(True, guarded()) for _ in range(8)])
    dirty = side(attempt(True, guarded(LAYERING)), *[attempt(True, guarded()) for _ in range(7)])
    assert gate.decide(champion, clean).verdict == gate.ACCEPT
    assert gate.decide(champion, dirty).verdict == gate.INCONCLUSIVE


# --- repeated attempts, and the record -----------------------------------------------------------------


def test_with_repeated_attempts_a_check_regresses_when_its_mean_score_falls() -> None:
    champion = side(*[[attempt(False), attempt(False)] for _ in range(8)])
    steady = side(*[[attempt(), attempt()] for _ in range(8)])
    flaky = side([attempt(), attempt(in_scope=0.0)], *[[attempt(), attempt()] for _ in range(7)])
    half = side(*[[attempt(True), attempt(False)] for _ in range(8)])

    assert gate.decide(champion, steady).verdict == gate.ACCEPT
    found = gate.decide(champion, flaky)
    assert found.verdict == gate.REJECT and "from 1 to 0.5" in found.regressions[0].detail
    partial = gate.decide(champion, half)  # every task at one of two: a difference of a half on each
    assert partial.verdict == gate.ACCEPT and partial.difference == 0.5
    assert partial.test is not None and partial.test.p_value == pytest.approx(2 * 0.5**8)


def test_the_same_evidence_and_seed_give_the_same_decision_and_many_tasks_record_the_seed() -> None:
    champion, candidate = solved(*[False] * 30), solved(*[True] * 20, *[False] * 10)
    first, again = gate.decide(champion, candidate, seed=5), gate.decide(champion, candidate, seed=5)

    assert first == again and first.seed == 5
    assert first.test is not None and first.test.seed == 5 and "seed 5" in first.test.method
    assert first.verdict == gate.ACCEPT
    record = json.loads(json.dumps(gate.to_json(first)))
    assert record["verdict"] == "accept" and record["test"]["p_value"] == first.test.p_value
    assert record["criteria"][0] == {
        "name": gate.NO_REGRESSION,
        "status": "pass",
        "detail": record["criteria"][0]["detail"],
    }
    assert (record["metric"], record["alpha"], record["seed"]) == ("solved", stats.ALPHA, 5)


def test_deciding_on_twice_the_tasks_takes_about_twice_as_long() -> None:
    def seconds(tasks: int) -> float:
        champion = side(*[attempt(number % 3 == 0, guarded()) for number in range(tasks)])
        candidate = side(*[attempt(number % 2 == 0, guarded()) for number in range(tasks)])
        best = math.inf
        for _ in range(3):
            start = time.perf_counter()
            gate.decide(champion, candidate)
            best = min(best, time.perf_counter() - start)
        return best

    assert seconds(8000) < 3 * seconds(4000)
