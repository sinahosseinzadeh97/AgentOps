"""Comparing runs: what may be compared, what is left out of a comparison and counted, and the report.

The numbers come from synthetic outcomes or from experiments recorded here without a container. None of
them is evidence about an agent.
"""

import json
import math
import time
import uuid
from dataclasses import replace
from decimal import Decimal

import numpy as np
import pytest
import trials
from sqlalchemy.orm import Session
from synthetic import outcomes

from agenteval import comparison, report, stats
from agenteval.agents import add_agent
from agenteval.experiments import ExperimentError, create_experiment
from agenteval.metrics import MERGE_READY, SOLVED, MetricValue
from agenteval.models import AgentConfig, DatasetVersion, Experiment
from agenteval.tasks import create_dataset_version, freeze_dataset

Agents = dict[str, AgentConfig]
TASKS = [uuid.UUID(int=number) for number in range(1, 5001)]
NO_VERDICT = "the attempt is infra failed, so it was not graded"


def side(label: str, rows: object) -> comparison.Side:
    """One run's outcomes, a row of attempts per task. None is an attempt whose outcome is unavailable."""
    attempts = {
        TASKS[index]: [
            MetricValue(
                SOLVED, None if value is None else bool(value), NO_VERDICT if value is None else None, ()
            )
            for value in row
        ]
        for index, row in enumerate(rows)  # type: ignore[call-overload]
    }
    return comparison.Side(uuid.uuid4(), label, attempts)


def run_of(experiment: Experiment, agent: str) -> uuid.UUID:
    return next(run.id for run in experiment.runs if run.agent_config.name == agent)


@pytest.fixture
def models(session: Session) -> Agents:
    """Two configurations of kind `real`. Nothing here runs them: their attempts are recorded by hand."""
    found = {
        name: add_agent(
            session, name=name, kind="real", harbor_agent="codex", kwargs={}, model=name, needs_network=True
        )
        for name in ("model-a", "model-b")
    }
    session.commit()
    return found


# --- unavailable is not a failure -------------------------------------------------------------------


def test_an_unavailable_attempt_is_left_out_and_counted_never_treated_as_a_failure() -> None:
    a, b = (matrix[:, 0] for matrix in outcomes(40, 1, 0.75, 0.5))
    lost = [
        int(index) for index in np.flatnonzero(b)[:5]
    ]  # A's attempt got no verdict on five tasks B solved
    kept = [index for index in range(40) if index not in lost]
    with_gaps = [[None] if index in lost else [value] for index, value in enumerate(a)]
    as_failures = [[False] if index in lost else [value] for index, value in enumerate(a)]

    found = comparison.pair(side("A", with_gaps), side("B", b[:, None]), 1, seed=1)
    without = comparison.pair(side("A", a[kept, None]), side("B", b[kept, None]), 1, seed=1)
    wrong = comparison.pair(side("A", as_failures), side("B", b[:, None]), 1, seed=1)

    assert (found.tasks, found.left_out) == (35, 5)
    assert found.left_out_reasons == {f"A: {NO_VERDICT}": 5}
    assert found.test.detail == without.test.detail
    assert found.test.p_value == without.test.p_value
    assert found.difference.value == pytest.approx(without.difference.value)
    assert (found.difference.low, found.difference.high) == (without.difference.low, without.difference.high)
    # Counted as failures, the same five tasks would each be a task only B solved.
    assert wrong.tasks == 40
    assert wrong.test.detail["only_b"] == found.test.detail["only_b"] + 5
    assert wrong.difference.value < found.difference.value


def test_a_task_is_compared_on_the_attempts_that_were_decided() -> None:
    """With repeated attempts, one lost attempt costs that attempt, not the task; a task with none left is left out."""
    a = [[True, True, None], [True, False, True], [None, None, None], [True, True, True]] * 6
    b = [[False, False, False], [False, True, False], [True, True, True], [False, False, True]] * 6

    found = comparison.pair(side("A", a), side("B", b), 3, seed=1)

    assert (found.tasks, found.left_out) == (18, 6)
    assert found.left_out_reasons == {f"A: {NO_VERDICT}": 6}
    assert found.test.name == "cmh" and found.test.n == 18
    assert found.rate_a == pytest.approx((1 + 2 / 3 + 1) / 3)  # 2 of the 2 decided attempts, not 2 of 3
    assert found.rate_b == pytest.approx((0 + 1 / 3 + 1 / 3) / 3)
    assert found.difference.value == pytest.approx(found.rate_a - found.rate_b)
    expected = stats.cmh([(2, 0, 0, 3), (2, 1, 1, 2), (3, 0, 1, 2)] * 6)
    assert found.test.p_value == pytest.approx(expected.p_value)


def test_when_nothing_was_decided_every_number_is_missing_with_its_reason() -> None:
    nothing = [[None]] * 12
    found = comparison.pair(side("A", nothing), side("B", nothing), 1, seed=1)

    assert (found.tasks, found.left_out) == (0, 12)
    assert found.left_out_reasons == {f"A: {NO_VERDICT}": 12, f"B: {NO_VERDICT}": 12}
    assert (found.rate_a, found.rate_b) == (None, None)
    for missing in (found.difference.value, found.test.p_value, found.minimum_detectable_effect.value):
        assert missing is None
    for reason in (found.difference.reason, found.test.reason, found.minimum_detectable_effect.reason):
        assert (reason or "").startswith(stats.NOT_ENOUGH)


# --- which test, and what each result carries -------------------------------------------------------


def test_one_attempt_per_task_is_tested_with_mcnemar_and_repeated_attempts_with_cmh() -> None:
    a, b = outcomes(40, 3, 0.75, 0.5)

    single = comparison.pair(side("A", a[:, :1]), side("B", b[:, :1]), 1, seed=3)
    repeated = comparison.pair(side("A", a), side("B", b), 3, seed=3)

    assert single.test.name == "mcnemar"
    assert single.test.p_value == stats.mcnemar(a[:, 0].tolist(), b[:, 0].tolist()).p_value
    assert repeated.test.name == "cmh" and repeated.test.p_value is not None
    for found, matrix_a, matrix_b in ((single, a[:, :1], b[:, :1]), (repeated, a, b)):
        per_task = matrix_a.mean(axis=1) - matrix_b.mean(axis=1)
        expected = stats.bootstrap_mean(per_task, seed=3)
        assert found.difference.value == pytest.approx(per_task.mean())
        assert (found.difference.low, found.difference.high) == (expected.low, expected.high)
        assert (found.difference.n, found.difference.seed, found.test.n) == (40, 3, 40)
        assert "bootstrap" in found.difference.method and "seed 3" in found.difference.method
        assert found.minimum_detectable_effect.value == stats.minimum_detectable_effect(per_task).value


def test_repeated_attempts_carry_a_task_level_test_beside_cmh_and_each_says_what_it_asks() -> None:
    a, b = outcomes(40, 3, 0.75, 0.5)

    single = comparison.pair(side("A", a[:, :1]), side("B", b[:, :1]), 1, seed=3)
    repeated = comparison.pair(side("A", a), side("B", b), 3, seed=3)

    assert single.task_level is None  # with one attempt per task McNemar's test is already about tasks
    level = repeated.task_level
    assert level is not None and level.name == "sign-flip"
    expected = stats.sign_flip(a.mean(axis=1) - b.mean(axis=1), seed=3)
    assert (level.p_value, level.seed, level.n) == (expected.p_value, 3, 40)
    assert "on these tasks" in (repeated.test.note or "")  # CMH: these tasks, each attempt a separate try
    assert "tasks like these" in (level.note or "")  # sign-flip: the tasks are the sample
    methods = comparison._methods(3)
    assert "task_level" in methods and "task_level" not in comparison._methods(1)
    assert "takes the tasks as given" in methods["cmh"] and "sample" in methods["task_level"]


def test_copies_of_a_deterministic_attempt_move_cmh_and_not_the_task_level_test() -> None:
    a = np.array([[True]] * 9 + [[False]] * 3)
    b = np.array([[False]] * 7 + [[True]] * 5)

    once = comparison.pair(side("A", a), side("B", b), 1, seed=1)
    copied = comparison.pair(
        side("A", np.repeat(a, 5, axis=1)), side("B", np.repeat(b, 5, axis=1)), 5, seed=1
    )

    assert copied.task_level is not None and copied.task_level.p_value == pytest.approx(once.test.p_value)
    assert (copied.test.p_value or 1.0) < (once.test.p_value or 0.0) / 10


def test_a_difference_over_few_tasks_carries_the_warning_about_its_interval() -> None:
    a = [[True]] * 4 + [[False]] * 7
    b = [[False]] * 11
    found = comparison.pair(side("A", a), side("B", b), 1, seed=1)
    assert found.difference.low is not None and "too narrow" in (found.difference.note or "")
    assert found.test.underpowered and found.test.p_value == pytest.approx(0.125)
    left = comparison.passes(side("A", [[True, False], [True, None], [False, False]]).attempts, 2, seed=1)[1]
    assert "1 of 3 tasks" in (left.at_least_one.note or "") and "too narrow" in (left.at_least_one.note or "")


def test_a_comparison_that_could_not_have_found_a_difference_says_so() -> None:
    """Two agents that agree on every task: no p-value, no interval, and the reasons instead."""
    same = [[True]] * 6 + [[False]] * 5
    found = comparison.pair(side("A", same), side("B", same), 1, seed=1)

    assert found.difference.value == 0.0 and found.difference.low is None
    assert "same value" in (found.difference.reason or "")
    assert found.test.p_value is None and "no discordant pairs" in (found.test.reason or "")
    assert found.minimum_detectable_effect.value is None


def test_pass_k_is_estimated_per_task_and_leaves_out_tasks_with_too_few_decided_attempts() -> None:
    rows = [[True, False, True], [False, False, False], [True, True, None], [None, None, True]]
    found = comparison.passes(side("A", rows).attempts, 3, seed=1)

    assert [each.k for each in found] == [1, 2, 3]
    one, two, three = found
    assert one.at_least_one.value == pytest.approx((2 / 3 + 0 + 1 + 1) / 4)
    assert one.every_one.value == pytest.approx(one.at_least_one.value)
    assert two.at_least_one.value == pytest.approx((1 + 0 + 1) / 3)  # the fourth task has one decided attempt
    assert two.every_one.value == pytest.approx((1 / 3 + 0 + 1) / 3)
    assert (two.at_least_one.n, three.at_least_one.n) == (3, 2)
    assert "1 of 4 tasks" in (two.at_least_one.note or "") and "2 of 4 tasks" in (
        three.at_least_one.note or ""
    )
    assert three.every_one.value == pytest.approx(0.0) and three.at_least_one.value == pytest.approx(0.5)
    assert all(
        each.at_least_one.low is not None for each in found
    )  # the tasks differ, so each has an interval


def test_cost_that_was_not_recorded_is_unavailable_never_zero() -> None:
    recorded = {TASKS[0]: [0.10, 0.30], TASKS[1]: [0.40, 0.40], TASKS[2]: [0.10, 0.10]}
    gap = {**recorded, TASKS[2]: [0.10, None]}

    full = comparison.recorded_mean(recorded, "cost", seed=1)
    missing = comparison.recorded_mean(gap, "cost", seed=1)
    nothing = comparison.recorded_mean({TASKS[0]: [], TASKS[1]: []}, "cost", seed=1)

    assert full.value == pytest.approx((0.20 + 0.40 + 0.10) / 3) and full.n == 3 and full.low is not None
    assert (missing.value, missing.low) == (None, None)
    assert missing.reason == "unavailable: cost was not recorded for 1 of 6 finished attempts"
    assert (full.n, missing.n) == (3, 3)  # tasks, in both
    assert nothing.value is None and "no attempt finished" in (nothing.reason or "")


def test_the_time_only_doubles_when_the_tasks_double() -> None:
    def seconds(tasks: int) -> float:
        a, b = outcomes(tasks, 2, 0.6, 0.5)
        first, second = side("A", a), side("B", b)
        best = math.inf
        for _ in range(3):
            start = time.perf_counter()
            comparison.pair(first, second, 2, seed=1)
            comparison.passes(first.attempts, 2, seed=1)
            best = min(best, time.perf_counter() - start)
        return best

    assert seconds(4000) < 3 * seconds(2000)


# --- the comparability guard ------------------------------------------------------------------------


def test_runs_on_different_dataset_versions_are_not_compared(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    tasks = [member.task_version for member in bench.members]
    newer = create_dataset_version(session, "bench", tasks[:3])
    freeze_dataset(session, newer)
    first = create_experiment(session, "on-v1", bench.id, [agents["oracle"].id], 1)
    second = create_experiment(session, "on-v2", newer.id, [agents["nop"].id], 1)

    with pytest.raises(ExperimentError) as refused:
        comparison.compare(session, [first.runs[0].id, second.runs[0].id])

    assert refused.value.code == "different_dataset_version"
    assert "bench v1" in refused.value.message and "bench v2" in refused.value.message
    assert "on-v1/oracle" in refused.value.message and "on-v2/nop" in refused.value.message


def test_runs_with_different_attempt_budgets_are_not_compared(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    once = create_experiment(session, "once", bench.id, [agents["oracle"].id], 1)
    thrice = create_experiment(session, "thrice", bench.id, [agents["nop"].id], 3)

    with pytest.raises(ExperimentError) as refused:
        comparison.compare(session, [once.runs[0].id, thrice.runs[0].id])

    assert refused.value.code == "different_attempt_budget"
    assert "1 attempt" in refused.value.message and "3 attempts" in refused.value.message


@pytest.mark.parametrize("other", ["fixture-alt-fix", "oracle"])
def test_a_simulated_or_reference_agent_is_never_compared_against_a_real_one(
    session: Session, bench: DatasetVersion, agents: Agents, models: Agents, other: str
) -> None:
    mixed = create_experiment(session, "mixed", bench.id, [models["model-a"].id, agents[other].id], 1)
    runs = [run.id for run in mixed.runs]

    for order in (runs, runs[::-1]):
        with pytest.raises(ExperimentError) as refused:
            comparison.compare(session, order)
        assert refused.value.code == "simulated_against_real"
        assert agents[other].kind in refused.value.message and "real" in refused.value.message


def test_one_run_that_does_not_belong_refuses_the_whole_report(
    session: Session, bench: DatasetVersion, agents: Agents, models: Agents
) -> None:
    mixed = create_experiment(
        session, "three", bench.id, [agents["oracle"].id, agents["nop"].id, models["model-a"].id], 1
    )
    with pytest.raises(ExperimentError) as refused:
        comparison.compare(session, [run.id for run in mixed.runs])
    assert refused.value.code == "simulated_against_real"


def test_a_run_is_not_compared_with_itself_and_an_unknown_run_is_not_found(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    experiment = create_experiment(session, "alone", bench.id, [agents["oracle"].id], 1)
    run = experiment.runs[0].id
    with pytest.raises(ExperimentError) as twice:
        comparison.compare(session, [run, run])
    assert twice.value.code == "same_run"
    with pytest.raises(ExperimentError) as single:
        comparison.compare(session, [run])
    assert single.value.code == "too_few_runs"
    with pytest.raises(ExperimentError) as unknown:
        comparison.compare(session, [run, uuid.uuid4()])
    assert unknown.value.code == "not_found"


def test_one_report_takes_at_most_six_runs(session: Session, bench: DatasetVersion, agents: Agents) -> None:
    """Seven runs are 21 pairs: a family that large leaves each comparison almost no power after correction."""
    extra = add_agent(session, name="probe", kind="simulated", harbor_agent="probe", kwargs={})
    experiment = create_experiment(
        session, "many", bench.id, [agent.id for agent in (*agents.values(), extra)], 1
    )
    runs = [run.id for run in experiment.runs]
    assert len(runs) == comparison.MAX_RUNS + 1

    with pytest.raises(ExperimentError) as refused:
        comparison.compare(session, runs)
    assert refused.value.code == "too_many_runs" and "at most 6" in refused.value.message
    assert len(comparison.compare(session, runs[: comparison.MAX_RUNS]).runs) == comparison.MAX_RUNS


def test_comparable_runs_pass_the_guard(
    session: Session, bench: DatasetVersion, agents: Agents, models: Agents
) -> None:
    """Reference against simulated (neither calls a model), real against real, and across experiments."""
    first = create_experiment(session, "first", bench.id, [agents["oracle"].id, models["model-a"].id], 2)
    second = create_experiment(
        session, "second", bench.id, [agents["fixture-alt-fix"].id, models["model-b"].id], 2
    )
    no_model = comparison.compare(session, [run_of(first, "oracle"), run_of(second, "fixture-alt-fix")])
    real = comparison.compare(session, [run_of(first, "model-a"), run_of(second, "model-b")])

    assert [each.run.label for each in no_model.runs] == ["first/oracle", "second/fixture-alt-fix"]
    assert [each.run.agent_kind for each in real.runs] == ["real", "real"]
    assert any("no model" in caveat for caveat in no_model.caveats)
    assert not any("no model" in caveat for caveat in real.caveats)
    assert any("draft" in caveat for caveat in real.caveats)  # nothing has run: the report says so
    # Two attempts of a deterministic agent are copies, and CMH would count them as two tries.
    assert any("copies" in caveat for caveat in no_model.caveats)
    assert not any("copies" in caveat for caveat in real.caveats)


# --- the report -------------------------------------------------------------------------------------


@pytest.fixture
def recorded(session: Session, bench: DatasetVersion, agents: Agents) -> Experiment:
    return trials.mixed_outcomes(session, bench, agents)


def _report(session: Session, experiment: Experiment, *names: str, **options: object) -> comparison.Report:
    return comparison.compare(session, [run_of(experiment, name) for name in names], **options)  # type: ignore[arg-type]


def test_a_report_states_the_dataset_the_agents_the_methods_and_the_corrections(
    session: Session, bench: DatasetVersion, agents: Agents, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "fixture-wrong-fix", "nop", seed=9)

    assert (found.dataset.name, found.dataset.version, found.dataset.tasks) == ("bench", 1, 4)
    assert found.dataset.integrity_hash == bench.integrity_hash and found.dataset.state == "frozen"
    assert (found.metric, found.attempts_per_task, found.seed, found.alpha) == (SOLVED, 1, 9, 0.05)
    assert [each.run.agent_config_hash for each in found.runs] == [
        agents[name].config_hash for name in ("oracle", "fixture-wrong-fix", "nop")
    ]
    assert found.corrections == ["holm", "bonferroni"]
    assert {
        "rate",
        "difference",
        "mcnemar",
        "corrections",
        "pass_k",
        "minimum_detectable_effect",
        "pareto",
    } <= set(found.methods)
    assert "cmh" not in found.methods  # one attempt per task: the stratified test was not used
    assert any("no model" in caveat for caveat in found.caveats)
    assert found == _report(
        session, recorded, "oracle", "fixture-wrong-fix", "nop", seed=9
    )  # same seed, same report


def test_a_runs_rate_is_over_its_decided_attempts_with_the_rest_counted_and_explained(
    session: Session, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "nop")
    oracle, nop = found.runs

    assert (oracle.met, oracle.decided, oracle.unavailable) == (4, 4, 0)
    assert oracle.rate.value == 1.0 and oracle.rate.low == pytest.approx(stats.wilson(4, 4).low)
    assert (nop.attempts, nop.met, nop.decided, nop.unavailable) == (4, 0, 2, 2)
    assert (nop.rate.value, nop.rate.n) == (0.0, 2)  # 0 of 2, not 0 of 4
    assert nop.rate.high == pytest.approx(stats.wilson(0, 2).high)
    assert sorted(nop.reasons.values()) == [1, 1]
    assert any("infra failed" in reason for reason in nop.reasons)
    assert any("verifier recorded no score" in reason for reason in nop.reasons)

    (against,) = found.comparisons
    assert (against.a, against.b) == (oracle.run.run_id, nop.run.run_id)
    assert (against.tasks, against.left_out) == (2, 2)
    assert all(reason.startswith("full/nop: ") for reason in against.left_out_reasons)
    assert against.test.detail == {"both": 0, "only_a": 2, "only_b": 0, "neither": 0}


def test_corrections_cover_every_comparison_of_the_report_whatever_the_data_turned_out_to_be(
    session: Session, recorded: Experiment
) -> None:
    """The family is the pairs that were asked for. One that could not be tested still counts, as one that
    found nothing: a family that shrank with the data would make the correction depend on the outcome."""
    found = _report(session, recorded, "oracle", "fixture-wrong-fix", "nop")
    pairs = {(each.a, each.b): each for each in found.comparisons}
    ids = [each.run.run_id for each in found.runs]
    solved_none = pairs[(ids[1], ids[2])]  # fixture-wrong-fix against nop: neither solved anything

    assert found.family == len(found.comparisons) == 3
    assert solved_none.test.p_value is None and "no discordant pairs" in (solved_none.test.reason or "")
    assert (solved_none.p_holm, solved_none.p_bonferroni) == (None, None)
    adjusted = stats.adjust(
        [1.0 if each.test.p_value is None else each.test.p_value for each in found.comparisons]
    )
    for index, each in enumerate(found.comparisons):
        if each.test.p_value is not None:
            assert each.p_holm == pytest.approx(adjusted["holm"][index])
            assert each.p_bonferroni == pytest.approx(adjusted["bonferroni"][index])
    assert pairs[(ids[0], ids[1])].test.p_value == pytest.approx(0.125)  # four discordant pairs, all one way
    assert pairs[(ids[0], ids[1])].p_bonferroni == pytest.approx(0.375)  # times three pairs, not two
    assert pairs[(ids[0], ids[1])].p_holm == pytest.approx(0.375)


def test_the_task_level_test_is_corrected_over_the_same_family(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    order = sorted(member.task_version.task_key for member in bench.members)

    def verdict(agent: str, task: str, attempt_no: int) -> bool:
        if agent == "oracle":
            return True
        return agent == "nop" and order.index(task) < 2 and attempt_no == 1

    chosen = [agents[name] for name in ("oracle", "fixture-wrong-fix", "nop")]
    experiment = trials.graded_experiment(session, bench, chosen, "twice", verdict, attempts=2)
    found = comparison.compare(session, [run_of(experiment, agent.name) for agent in chosen])

    levels = [each.task_level for each in found.comparisons]
    assert all(level is not None and level.name == "sign-flip" for level in levels)
    adjusted = stats.adjust([1.0 if level.p_value is None else level.p_value for level in levels])  # type: ignore[union-attr]
    for index, each in enumerate(found.comparisons):
        if each.task_level.p_value is None:  # type: ignore[union-attr]
            assert (each.task_level_p_holm, each.task_level_p_bonferroni) == (None, None)
        else:
            assert each.task_level_p_holm == pytest.approx(adjusted["holm"][index])
            assert each.task_level_p_bonferroni == pytest.approx(adjusted["bonferroni"][index])
    assert any(each.task_level_p_holm is not None for each in found.comparisons)
    text = report.to_markdown(found)
    assert "sign-flip" in text and "Task-level test" in text and "tasks like these" in text


def test_an_unrecorded_cost_gives_a_run_no_place_on_the_cost_front(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    """oracle solves everything and records no cost. As a cost of zero it would beat every other run."""
    chosen = [agents[name] for name in ("oracle", "fixture-alt-fix", "fixture-regression")]
    experiment = trials.graded_experiment(
        session,
        bench,
        chosen,
        "costed",
        lambda agent, _task, _no: agent != "fixture-regression",
        cost={"fixture-alt-fix": Decimal("0.50"), "fixture-regression": Decimal("0.20")},
        seconds={"oracle": 5.0, "fixture-alt-fix": 60.0, "fixture-regression": 60.0},
    )
    found = _report(session, experiment, "oracle", "fixture-alt-fix", "fixture-regression")
    oracle, alt_fix, regression = (each.run.run_id for each in found.runs)
    by_cost, by_duration = found.fronts

    assert found.runs[0].cost_usd.value is None
    assert found.runs[0].cost_usd.reason == "unavailable: cost was not recorded for 4 of 4 finished attempts"
    assert found.runs[1].cost_usd.value == pytest.approx(0.50)
    assert (by_cost.against, by_duration.against) == ("cost_usd", "duration_seconds")
    assert by_cost.front == [alt_fix, regression]  # more solved for more money: neither beats the other
    assert by_cost.beaten == [] and list(by_cost.unavailable) == [oracle]
    assert "cost was not recorded" in by_cost.unavailable[oracle]
    assert by_duration.front == [oracle] and by_duration.beaten == [alt_fix, regression]
    assert found.runs[1].duration_seconds.value == pytest.approx(60.0, abs=2.0)


def test_an_outcome_no_judge_has_scored_compares_as_not_enough_data(
    session: Session, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "fixture-wrong-fix", metric=MERGE_READY)
    (against,) = found.comparisons

    assert all(each.rate.value is None and each.decided == 0 for each in found.runs)
    assert all("code-review" in "".join(each.reasons) for each in found.runs)
    assert (against.tasks, against.left_out) == (0, 4)
    assert against.test.p_value is None and against.difference.value is None
    assert found.family == 1  # the pair that was asked for, though nothing could be tested


def test_a_run_is_named_by_its_id_or_by_experiment_and_agent(session: Session, recorded: Experiment) -> None:
    oracle = run_of(recorded, "oracle")
    assert comparison.resolve_run(session, str(oracle)) == oracle
    assert comparison.resolve_run(session, "full/oracle") == oracle
    for unknown in ("full/no-such-agent", "no-such-experiment/oracle", "oracle", str(uuid.uuid4())):
        with pytest.raises(ExperimentError) as missing:
            comparison.resolve_run(session, unknown)
        assert missing.value.code == "not_found"


def test_a_slash_in_a_name_is_no_obstacle_and_a_reference_that_fits_two_runs_is_refused(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    """Names are unique in the database, but either may hold a slash, so one reference can fit two runs."""
    slashed = add_agent(session, name="b/c", kind="simulated", harbor_agent="x", kwargs={})
    plain = add_agent(session, name="c", kind="simulated", harbor_agent="y", kwargs={})
    outer = create_experiment(session, "a", bench.id, [slashed.id, agents["nop"].id], 1)
    inner = create_experiment(session, "a/b", bench.id, [plain.id, agents["oracle"].id], 1)

    assert comparison.resolve_run(session, "a/nop") == run_of(outer, "nop")
    assert comparison.resolve_run(session, "a/b/oracle") == run_of(inner, "oracle")
    with pytest.raises(ExperimentError) as twice:
        comparison.resolve_run(
            session, "a/b/c"
        )  # experiment a with agent b/c, or experiment a/b with agent c
    assert twice.value.code == "ambiguous_run" and "2 runs" in twice.value.message
    assert comparison.resolve_run(session, str(run_of(outer, "b/c"))) == run_of(outer, "b/c")


def test_a_seed_or_an_outcome_the_service_cannot_use_is_refused_before_anything_is_computed(
    session: Session, recorded: Experiment
) -> None:
    """The command line reaches the service without the API's checks, so the service makes its own."""
    for seed in (-1, 2**32):
        with pytest.raises(ExperimentError) as refused:
            _report(session, recorded, "oracle", "nop", seed=seed)
        assert refused.value.code == "invalid_seed"
    with pytest.raises(ExperimentError) as unknown:
        _report(session, recorded, "oracle", "nop", metric="fastest")
    assert unknown.value.code == "unknown_metric"


# --- export -----------------------------------------------------------------------------------------


def test_the_json_export_is_plain_data_that_states_what_the_report_rests_on(
    session: Session, bench: DatasetVersion, agents: Agents, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "fixture-wrong-fix")
    exported = json.loads(json.dumps(report.to_json(found)))

    assert exported["dataset"]["integrity_hash"] == bench.integrity_hash
    assert exported["dataset"]["version"] == 1
    assert exported["runs"][0]["run"]["agent_config_hash"] == agents["oracle"].config_hash
    assert exported["runs"][0]["run"]["run_id"] == str(found.runs[0].run.run_id)
    assert exported["corrections"] == ["holm", "bonferroni"] and exported["family"] == 1
    assert exported["comparisons"][0]["test"]["p_value"] == pytest.approx(0.125)
    assert exported["comparisons"][0]["difference"]["low"] is None  # every task differs alike: no interval
    assert exported["runs"][0]["cost_usd"]["value"] is None  # never 0


def test_the_markdown_export_states_the_dataset_the_hashes_the_methods_and_the_corrections(
    session: Session, bench: DatasetVersion, agents: Agents, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "fixture-wrong-fix", "nop")
    text = report.to_markdown(found)

    assert "bench v1" in text and str(bench.integrity_hash) in text
    for name in ("oracle", "fixture-wrong-fix", "nop"):
        assert agents[name].config_hash in text and f"full/{name}" in text
    for words in ("McNemar", "Wilson", "Holm", "Bonferroni", "bootstrap", "seed", "not enough data"):
        assert words in text
    assert "call no model" in text  # these runs are no evidence about a real agent, and the report says so
    assert "unavailable" in text and "$0" not in text
    assert text == report.to_markdown(found) and text.endswith("\n")


def test_a_name_cannot_break_the_markdown_or_smuggle_any_in(session: Session, bench: DatasetVersion) -> None:
    hostile = "[x](javascript:alert(1)) `c` <img src=x> \\| # *b*"
    odd = add_agent(session, name="pipe|and\nnewline", kind="simulated", harbor_agent="x", kwargs={})
    worse = add_agent(session, name=hostile, kind="simulated", harbor_agent="y", kwargs={})
    experiment = create_experiment(session, "odd", bench.id, [odd.id, worse.id], 1)
    text = report.to_markdown(comparison.compare(session, [run.id for run in experiment.runs]))

    rows = [line for line in text.splitlines() if "pipe" in line and line.startswith("|")]
    assert rows and all("pipe\\|and newline" in line for line in rows)
    escaped = "\\[x\\](javascript:alert(1)) \\`c\\` &lt;img src=x&gt; \\\\\\| \\# \\*b\\*"
    assert escaped in text
    for live in ("[x](", "`c`", "<img", " # *b*"):
        assert live not in text
    columns = {line.count(" | ") for line in text.splitlines() if line.startswith("| odd/")}
    assert len(columns) <= 3  # every row of a table has that table's number of columns


def test_the_markdown_names_each_run_by_its_id_and_never_prints_a_missing_hash_as_a_value(
    session: Session, recorded: Experiment
) -> None:
    found = _report(session, recorded, "oracle", "nop")
    text = report.to_markdown(found)
    assert all(str(each.run.run_id) in text for each in found.runs)
    unhashed = replace(found, dataset=replace(found.dataset, integrity_hash=None))
    assert "Integrity hash: not recorded" in report.to_markdown(unhashed)
    assert "None" not in report.to_markdown(unhashed)
