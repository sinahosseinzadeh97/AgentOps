"""The statistics, each checked against scipy or statsmodels and against a second derivation of the same number.

The demo benchmark cannot exercise any of this: its fixture agents are deterministic, so their results
have no variance. Every outcome below is synthetic, drawn with a fixed seed, and says nothing about any agent.
"""

import itertools
import math
import time
from collections.abc import Callable, Iterator

import numpy as np
import pytest
from scipy import stats as sp
from statsmodels.stats.contingency_tables import StratifiedTable
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import proportion_confint
from synthetic import Outcomes, differences, outcomes, tables

from agenteval import stats

# --- Wilson -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("met", "decided"), [(0, 11), (11, 11), (7, 11), (1, 1), (0, 1), (173, 400)])
def test_wilson_matches_scipy_statsmodels_and_the_closed_form(met: int, decided: int) -> None:
    found = stats.wilson(met, decided)
    z, rate = sp.norm.ppf(0.975), met / decided
    centre = (rate + z * z / (2 * decided)) / (1 + z * z / decided)
    half = z * math.sqrt(rate * (1 - rate) / decided + z * z / (4 * decided**2)) / (1 + z * z / decided)
    by_scipy = sp.binomtest(met, decided).proportion_ci(0.95, method="wilson")
    by_statsmodels = proportion_confint(met, decided, alpha=0.05, method="wilson")

    assert (found.value, found.n, found.level) == (rate, decided, 0.95)
    assert "Wilson" in found.method
    assert (found.low, found.high) == pytest.approx(
        (max(0.0, centre - half), min(1.0, centre + half)), abs=1e-12
    )
    assert (found.low, found.high) == pytest.approx((by_scipy.low, by_scipy.high), abs=1e-12)
    assert (found.low, found.high) == pytest.approx(by_statsmodels, abs=1e-12)
    assert 0 <= found.low <= rate <= found.high <= 1


def test_a_rate_over_nothing_has_no_value_and_no_interval() -> None:
    found = stats.wilson(0, 0)
    assert (found.value, found.low, found.high, found.n) == (None, None, None, 0)
    assert (found.reason or "").startswith(stats.NOT_ENOUGH)
    with pytest.raises(ValueError):
        stats.wilson(3, 2)


# --- McNemar ----------------------------------------------------------------------------------------


def test_mcnemar_is_the_exact_binomial_test_when_discordant_pairs_are_few() -> None:
    a, b = (matrix[:, 0] for matrix in outcomes(40, 1, 0.7, 0.5))
    only_a, only_b = int((a & ~b).sum()), int((~a & b).sum())
    assert 0 < only_a + only_b < stats.EXACT_BELOW  # the case this test is about

    found = stats.mcnemar(a.tolist(), b.tolist())

    assert found.detail == {
        "both": int((a & b).sum()),
        "only_a": only_a,
        "only_b": only_b,
        "neither": int((~a & ~b).sum()),
    }
    assert found.p_value == pytest.approx(sp.binomtest(only_a, only_a + only_b, 0.5).pvalue, rel=1e-12)
    assert found.n == 40 and "exact" in found.method


def test_mcnemar_is_the_chi_square_test_when_discordant_pairs_are_many() -> None:
    a, b = (matrix[:, 0] for matrix in outcomes(600, 1, 0.6, 0.5))
    only_a, only_b = int((a & ~b).sum()), int((~a & b).sum())
    assert only_a + only_b >= stats.EXACT_BELOW

    found = stats.mcnemar(a.tolist(), b.tolist())

    statistic = (only_a - only_b) ** 2 / (only_a + only_b)
    assert found.statistic == pytest.approx(statistic)
    assert found.p_value == pytest.approx(sp.chi2.sf(statistic, 1))
    assert "chi-square" in found.method and "exact" not in found.method


def test_mcnemar_counts_which_agent_won_each_discordant_task() -> None:
    """The mapping from two outcome lists to the table is where a sign error would hide."""
    a = [True, True, True, False, True, False]
    b = [False, False, False, False, True, True]
    forward, swapped = stats.mcnemar(a, b), stats.mcnemar(b, a)
    assert forward.detail == {"both": 1, "only_a": 3, "only_b": 1, "neither": 1}
    assert swapped.detail == {"both": 1, "only_a": 1, "only_b": 3, "neither": 1}
    assert forward.p_value == swapped.p_value == pytest.approx(sp.binomtest(1, 4, 0.5).pvalue)


def test_a_balanced_table_is_no_evidence_of_a_difference() -> None:
    """statsmodels' continuity correction gives p = 0.855 here; an even split is p = 1, so none is applied."""
    a = [True] * 20 + [False] * 20
    b = [False] * 15 + [True] * 5 + [True] * 15 + [False] * 5
    found = stats.mcnemar(a, b)
    assert (found.detail["only_a"], found.detail["only_b"]) == (15, 15)
    assert found.p_value == pytest.approx(1.0)


def test_mcnemar_says_not_enough_data_instead_of_a_p_value() -> None:
    agree = stats.mcnemar([True, False, True, True], [True, False, True, True])
    assert agree.p_value is None and agree.statistic is None
    assert (agree.reason or "").startswith(stats.NOT_ENOUGH) and "discordant" in (agree.reason or "")

    one = stats.mcnemar([True], [False])
    assert one.p_value is None and "one task" in (one.reason or "")

    none = stats.mcnemar([], [])
    assert none.p_value is None and "no task" in (none.reason or "")

    with pytest.raises(ValueError):
        stats.mcnemar([True, False], [True])


def test_few_discordant_pairs_cannot_reach_significance_and_the_result_says_so() -> None:
    found = stats.mcnemar([True] * 4 + [False] * 6, [False] * 10)
    assert found.p_value == pytest.approx(0.125)  # 2 * 0.5**4: the smallest value four pairs allow
    assert "smallest possible p-value" in (found.note or "")
    plenty = stats.mcnemar([True] * 12 + [False] * 6, [False] * 18)
    assert plenty.note is None
    assert found.underpowered and not plenty.underpowered


def test_mcnemar_rejects_a_true_null_no_more_often_than_it_claims() -> None:
    rng = np.random.default_rng(11)
    p_values = []
    for _ in range(1000):
        difficulty = rng.uniform(0.2, 0.8, size=60)  # both agents face the same tasks with the same skill
        found = stats.mcnemar((rng.random(60) < difficulty).tolist(), (rng.random(60) < difficulty).tolist())
        if found.p_value is not None:
            p_values.append(found.p_value)
    assert len(p_values) > 990
    assert np.mean(np.array(p_values) < stats.ALPHA) <= 0.06


# --- Cochran-Mantel-Haenszel ------------------------------------------------------------------------


def _no_difference_on_average(spread: float, runs: int) -> Iterator[Outcomes]:
    """Samples of two agents with no difference on average over tasks: 20 tasks, 10 attempts each.

    On each task A's chance is the task's own plus a shift and B's is the task's own minus it. With a spread
    of zero the two have the same chance on every task; otherwise each is better on some tasks.
    """
    rng = np.random.default_rng(2)
    for _ in range(runs):
        base, shift = rng.uniform(0.3, 0.7, size=(20, 1)), rng.normal(0, spread, size=(20, 1))
        yield rng.random((20, 10)) < base + shift, rng.random((20, 10)) < base - shift


def _rejections(test: Callable[[Outcomes], stats.Significance], spread: float, runs: int = 300) -> float:
    """How often `test` finds p < 0.05 for two agents with no difference on average over tasks."""
    found = [test(sample) for sample in _no_difference_on_average(spread, runs)]
    p_values = [each.p_value for each in found if each.p_value is not None]
    assert len(p_values) > runs - 10
    return float(np.mean(np.array(p_values) < stats.ALPHA))


def _cmh_rejections(spread: float) -> float:
    return _rejections(lambda sample: stats.cmh(tables(*sample)), spread)


def test_cmh_keeps_its_level_when_the_agents_have_the_same_chance_on_every_task() -> None:
    assert _cmh_rejections(spread=0.0) <= 0.07


def test_cmh_takes_the_tasks_as_given_and_says_so() -> None:
    """Agents that differ task by task but not on average: CMH finds a difference far more often than 5%.

    That is its question answered (they do differ on these tasks), and the wrong reading is "A is better
    on tasks like these". The result has to carry the difference between the two.
    """
    assert _cmh_rejections(spread=0.15) > 0.12
    found = stats.cmh([(2, 0, 0, 2)] * 6)
    assert "tasks taken as given" in found.method
    assert "on these tasks" in (found.note or "") and "other tasks" in (found.note or "")
    assert not found.underpowered


def test_cmh_matches_the_textbook_formula_and_statsmodels() -> None:
    a, b = outcomes(30, 4, 0.7, 0.45)
    strata = tables(a, b)

    found = stats.cmh(strata)

    a_met = np.array([row[0] for row in strata], dtype=float)
    n_a = np.array([row[0] + row[1] for row in strata], dtype=float)
    n_b = np.array([row[2] + row[3] for row in strata], dtype=float)
    met = np.array([row[0] + row[2] for row in strata], dtype=float)
    total = n_a + n_b
    expected = n_a * met / total
    variance = n_a * n_b * met * (total - met) / (total**2 * (total - 1))
    statistic = (a_met - expected).sum() ** 2 / variance.sum()
    by_statsmodels = StratifiedTable(
        [np.array([[r[0], r[1]], [r[2], r[3]]]) for r in strata]
    ).test_null_odds()

    assert found.statistic == pytest.approx(statistic)
    assert found.p_value == pytest.approx(sp.chi2.sf(statistic, 1))
    assert found.p_value == pytest.approx(by_statsmodels.pvalue)
    assert found.n == 30 and found.detail["strata"] == 30
    lowest, highest = np.maximum(0, met - n_b), np.minimum(n_a, met)
    criterion = min((expected - lowest).sum(), (highest - expected).sum())
    assert found.detail["mantel_fleiss"] == pytest.approx(criterion)


def test_cmh_does_not_depend_on_which_agent_is_named_first() -> None:
    a, b = outcomes(30, 3, 0.6, 0.4)
    assert stats.cmh(tables(a, b)).p_value == pytest.approx(stats.cmh(tables(b, a)).p_value)


def test_cmh_with_one_attempt_per_task_is_mcnemars_chi_square() -> None:
    a, b = outcomes(600, 1, 0.6, 0.5)
    only_a, only_b = int((a & ~b).sum()), int((~a & b).sum())
    found = stats.cmh(tables(a, b))
    assert found.statistic == pytest.approx((only_a - only_b) ** 2 / (only_a + only_b))
    assert found.p_value == pytest.approx(stats.mcnemar(a[:, 0].tolist(), b[:, 0].tolist()).p_value)


def test_cmh_finds_a_difference_that_pooling_the_tasks_would_hide() -> None:
    """A is better on every task but was mostly graded on the hard ones: pooled, B looks better."""
    hard, easy = (9, 21, 1, 9), (9, 1, 24, 6)  # A 30% against 10% on hard tasks, 90% against 80% on easy ones
    strata = [hard] * 4 + [easy] * 4
    a_met, a_missed, b_met, b_missed = (sum(row[i] for row in strata) for i in range(4))
    assert a_met / (a_met + a_missed) < b_met / (b_met + b_missed)  # the pooled rates point the wrong way
    found = stats.cmh(strata)
    assert found.p_value is not None and found.p_value < 0.01


@pytest.mark.parametrize(
    ("strata", "words"),
    [
        ([(2, 0, 0, 2)] * 6 + [(0, 0, 1, 1)], "empty"),
        ([(3, 0, 0, 3)], "one task"),
        ([], "no task"),
        ([(2, 0, 2, 0), (0, 2, 0, 2), (2, 0, 2, 0)], "ended the same way"),
        ([(2, 0, 0, 2), (2, 0, 2, 0), (2, 0, 2, 0)], "Mantel-Fleiss"),
    ],
)
def test_cmh_says_not_enough_data_instead_of_a_p_value(strata: list[stats.Table], words: str) -> None:
    found = stats.cmh(strata)
    assert found.p_value is None and found.statistic is None
    assert (found.reason or "").startswith(stats.NOT_ENOUGH) and words in (found.reason or "")


def test_cmh_answers_once_the_mantel_fleiss_criterion_is_met() -> None:
    assert stats.cmh([(2, 0, 0, 2)] * 5).p_value is None  # criterion 5.0: must exceed 5
    found = stats.cmh([(2, 0, 0, 2)] * 6)
    assert found.detail["mantel_fleiss"] == pytest.approx(6.0)
    assert found.p_value is not None and found.p_value < 0.01
    with pytest.raises(ValueError):
        stats.cmh([(2, -1, 0, 2), (1, 1, 1, 1)])


# --- the sign-flip permutation test, at the level of tasks -------------------------------------------


def _every_sign(values: np.ndarray) -> float:
    """The exact two-sided p-value, by going through every way of giving the differences a sign."""
    observed = abs(values.sum())
    sums = [abs(np.dot(signs, values)) for signs in itertools.product((1, -1), repeat=len(values))]
    return float(np.mean([total >= observed - 1e-12 for total in sums]))


def test_the_sign_flip_test_is_exact_on_few_tasks_and_matches_going_through_every_sign() -> None:
    values = np.array([0.5, -0.25, 1.0, 0.25, 0.0, 0.0, -1.0, 0.75, 0.5])
    found = stats.sign_flip(values)

    assert found.name == "sign-flip" and "exact" in found.method
    assert found.p_value == pytest.approx(_every_sign(values))
    assert found.statistic == pytest.approx(values.mean())
    # Two tasks show no difference: they stay in n and change nothing. Nothing was drawn, so there is no seed.
    assert (found.n, found.detail, found.seed) == (9, {"differing": 7, "assignments": 2**7}, None)
    assert stats.sign_flip(-values).p_value == pytest.approx(found.p_value)  # whichever run is named first
    assert "tasks like these" in (found.note or "") and "attempt" in (found.note or "")


def test_with_one_attempt_per_task_the_sign_flip_test_is_mcnemars_exact_test() -> None:
    a, b = outcomes(12, 1, 0.8, 0.4, seed=3)
    first, second = a[:, 0], b[:, 0]
    only_a, only_b = int((first & ~second).sum()), int((~first & second).sum())
    assert only_a + only_b >= 4

    found = stats.sign_flip(first.astype(float) - second.astype(float))

    assert found.p_value == pytest.approx(sp.binomtest(only_a, only_a + only_b, 0.5).pvalue)
    assert found.p_value == pytest.approx(stats.mcnemar(first.tolist(), second.tolist()).p_value)


def test_on_many_tasks_the_sign_flip_test_draws_with_a_seed_it_records() -> None:
    values = np.concatenate(
        [np.ones(24), -np.ones(12), np.zeros(10)]
    )  # 36 differing tasks: 2**36 assignments

    found = stats.sign_flip(values, seed=7)

    assert "Monte Carlo" in found.method and "seed 7" in found.method
    assert (found.n, found.seed, found.detail) == (46, 7, {"differing": 36, "resamples": stats.RESAMPLES})
    assert found.p_value == stats.sign_flip(values, seed=7).p_value  # the same seed, the same answer
    assert found.p_value != stats.sign_flip(values, seed=8).p_value
    # Differences of one size make the exact answer the binomial one, which the draws must come close to.
    assert found.p_value == pytest.approx(sp.binomtest(24, 36, 0.5).pvalue, abs=0.01)


def test_the_sign_flip_test_says_not_enough_data_instead_of_a_p_value() -> None:
    none, one, same = stats.sign_flip([]), stats.sign_flip([0.5]), stats.sign_flip([0.0, 0.0, 0.0])

    for found, words in ((none, "no task"), (one, "one task"), (same, "same rate on all 3 tasks")):
        assert found.p_value is None and found.statistic is None
        assert (found.reason or "").startswith(stats.NOT_ENOUGH) and words in (found.reason or "")
    with pytest.raises(ValueError):
        stats.sign_flip([0.5, math.nan])


def test_few_differing_tasks_cannot_reach_significance_and_the_sign_flip_result_says_so() -> None:
    five = stats.sign_flip([1.0] * 5 + [0.0] * 2)
    six = stats.sign_flip([1.0] * 6 + [0.0])

    assert five.p_value == pytest.approx(0.0625) and five.underpowered  # 2 * 0.5**5, above the level
    assert "smallest possible p-value is 0.0625" in (five.note or "")
    assert six.p_value == pytest.approx(0.03125) and not six.underpowered
    assert "smallest possible" not in (six.note or "")


def test_one_differing_task_is_as_far_from_zero_under_either_sign() -> None:
    """Two assignments, the same distance from zero: p is 1, counted like any other case."""
    values = np.array([0.0, 0.5, 0.0, 0.0])
    found = stats.sign_flip(values)

    assert found.p_value == pytest.approx(1.0) == _every_sign(values)
    assert found.underpowered and found.detail == {"differing": 1, "assignments": 2}
    assert "smallest possible p-value is 1" in (found.note or "")


def _sign_flip_rejections(spread: float) -> float:
    return _rejections(lambda sample: stats.sign_flip(differences(*sample), resamples=2000), spread)


def test_the_sign_flip_test_keeps_its_level_where_cmh_does_not() -> None:
    """The same samples as the two CMH tests above. Agents that differ task by task without differing on
    average are what this test's null describes, so it finds "a difference" about as often as it claims."""
    assert _sign_flip_rejections(spread=0.0) <= 0.07
    assert _sign_flip_rejections(spread=0.15) <= 0.07  # CMH: more than 12%, measured at 25%


def test_the_sign_flip_test_finds_a_difference_that_is_there() -> None:
    found = []
    for seed in range(100):
        a, b = outcomes(20, 3, 0.7, 0.4, seed=seed)
        found.append(stats.sign_flip(differences(a, b), resamples=2000).p_value)
    assert np.mean([p is not None and p < stats.ALPHA for p in found]) > 0.9


def test_copies_of_one_attempt_are_no_new_evidence_for_the_sign_flip_test() -> None:
    """A deterministic agent's repeated attempts are copies. Per task the rates stay what one attempt
    gave, so this test's answer stays; CMH counts every copy as an independent try and its p-value falls."""
    a = np.array([[True]] * 9 + [[False]] * 3)
    b = np.array([[False]] * 7 + [[True]] * 5)
    once = stats.sign_flip(differences(a, b))
    copied_a, copied_b = np.repeat(a, 5, axis=1), np.repeat(b, 5, axis=1)

    assert stats.sign_flip(differences(copied_a, copied_b)).p_value == once.p_value
    assert once.p_value == pytest.approx(stats.mcnemar(a[:, 0].tolist(), b[:, 0].tolist()).p_value)
    assert (stats.cmh(tables(copied_a, copied_b)).p_value or 1.0) < once.p_value / 10


# --- bootstrap --------------------------------------------------------------------------------------


def test_the_bootstrap_is_reproducible_and_records_its_seed() -> None:
    values = differences(*outcomes(60, 3, 0.7, 0.5))
    first, again, other = (stats.bootstrap_mean(values, seed=seed) for seed in (7, 7, 8))
    assert first == again
    assert first.seed == 7 and "seed 7" in first.method and other.seed == 8
    assert (first.low, first.high) != (other.low, other.high)
    assert first.value == pytest.approx(values.mean()) and first.n == 60 and first.level == 0.95
    assert first.low < first.value < first.high


def test_the_bootstrap_interval_agrees_with_an_independent_resampling_of_tasks() -> None:
    values = differences(*outcomes(60, 3, 0.7, 0.5))
    rng = np.random.default_rng(99)
    means = values[rng.integers(0, len(values), size=(20_000, len(values)))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    normal = sp.norm.ppf(0.975) * values.std(ddof=1) / math.sqrt(len(values))

    found = stats.bootstrap_mean(values)

    assert (found.low, found.high) == pytest.approx((low, high), abs=0.01)
    assert (found.low, found.high) == pytest.approx(
        (values.mean() - normal, values.mean() + normal), abs=0.02
    )


def test_the_bootstrap_interval_covers_the_truth_about_as_often_as_it_says() -> None:
    rng = np.random.default_rng(5)
    truth, covered, runs = 0.15, 0, 300
    for seed in range(runs):
        base = rng.uniform(0.2, 0.7, size=(80, 1))
        a, b = rng.random((80, 2)) < base + truth, rng.random((80, 2)) < base
        found = stats.bootstrap_mean(differences(a, b), seed=seed, resamples=2000)
        covered += found.low <= truth <= found.high
    assert 0.90 <= covered / runs <= 0.99


def test_the_bootstrap_interval_covers_less_than_it_claims_on_eleven_tasks() -> None:
    """At the size of the demo benchmark a 95% percentile interval is too narrow. This is why it carries a note."""
    rng = np.random.default_rng(1)
    covered = used = 0
    for seed in range(300):
        values = rng.choice([-1.0, 0.0, 1.0], size=11, p=(0.10, 0.65, 0.25))  # a true difference of 0.15
        found = stats.bootstrap_mean(values, seed=seed, resamples=2000)
        if found.low is not None:
            used += 1
            covered += found.low <= 0.15 <= found.high
    assert used > 280
    assert 0.80 <= covered / used <= 0.93


def test_an_interval_over_few_tasks_says_it_is_too_narrow_and_is_not_a_test() -> None:
    """Four tasks only A solved, seven ties: the interval excludes zero while the exact test gives p = 0.125."""
    few = stats.bootstrap_mean([1.0] * 4 + [0.0] * 7)
    assert few.low > 0
    assert stats.mcnemar([True] * 4 + [False] * 7, [False] * 11).p_value == pytest.approx(0.125)
    assert "too narrow" in (few.note or "") and "11 tasks" in (few.note or "")
    many = stats.bootstrap_mean(differences(*outcomes(60, 3, 0.7, 0.5)))
    assert many.note is None
    assert stats.bootstrap_mean([1.0] * 11).note is None  # no interval, so nothing to warn about


def test_the_bootstrap_gives_no_interval_when_resampling_can_show_no_spread() -> None:
    same = stats.bootstrap_mean([1.0] * 11)
    assert (same.value, same.low, same.high, same.n) == (1.0, None, None, 11)
    assert stats.NOT_ENOUGH in (same.reason or "") and "same value" in (same.reason or "")

    one = stats.bootstrap_mean([0.5])
    assert (one.value, one.low) == (0.5, None) and "one task" in (one.reason or "")

    nothing = stats.bootstrap_mean([])
    assert (nothing.value, nothing.n) == (None, 0) and stats.NOT_ENOUGH in (nothing.reason or "")


# --- multiple comparisons ---------------------------------------------------------------------------


def test_holm_and_bonferroni_match_their_definitions_and_statsmodels() -> None:
    p_values = [0.04, 0.001, 0.03, 0.5, 0.012]
    found = stats.adjust(p_values)

    count = len(p_values)
    holm, running = [0.0] * count, 0.0
    for rank, index in enumerate(np.argsort(p_values)):
        running = max(running, min(1.0, (count - rank) * p_values[index]))
        holm[index] = running
    assert found["bonferroni"] == pytest.approx([min(1.0, p * count) for p in p_values])
    assert found["holm"] == pytest.approx(holm)
    for method in stats.CORRECTIONS:
        assert found[method] == pytest.approx(multipletests(p_values, method=method)[1])
    assert all(h <= b for h, b in zip(found["holm"], found["bonferroni"], strict=True))
    assert all(adjusted >= raw for adjusted, raw in zip(found["holm"], p_values, strict=True))


def test_a_family_of_one_is_left_alone_and_an_empty_family_is_empty() -> None:
    assert stats.adjust([0.03]) == {"holm": [0.03], "bonferroni": [0.03]}
    assert stats.adjust([]) == {"holm": [], "bonferroni": []}


# --- pass@k and pass^k ------------------------------------------------------------------------------


@pytest.mark.parametrize(("solved", "decided"), [(0, 5), (5, 5), (2, 5), (1, 3), (3, 4), (1, 1)])
def test_pass_at_k_and_pass_hat_k_match_enumeration_and_the_hypergeometric(solved: int, decided: int) -> None:
    attempts = [True] * solved + [False] * (decided - solved)
    for k in range(1, decided + 1):
        draws = list(itertools.combinations(attempts, k))
        at_least_one, every_one = stats.pass_at_k(solved, decided, k), stats.pass_hat_k(solved, decided, k)
        assert at_least_one == pytest.approx(sum(any(draw) for draw in draws) / len(draws))
        assert every_one == pytest.approx(sum(all(draw) for draw in draws) / len(draws))
        assert at_least_one == pytest.approx(1 - sp.hypergeom.pmf(0, decided, solved, k))
        assert every_one == pytest.approx(sp.hypergeom.pmf(k, decided, solved, k))
        assert every_one <= solved / decided <= at_least_one
    for at_one in (stats.pass_at_k(solved, decided, 1), stats.pass_hat_k(solved, decided, 1)):
        assert at_one == pytest.approx(solved / decided)  # with one attempt both are the plain rate


def test_pass_k_is_unavailable_and_not_zero_with_fewer_decided_attempts_than_k() -> None:
    assert stats.pass_at_k(2, 2, 3) is None
    assert stats.pass_hat_k(2, 2, 3) is None
    with pytest.raises(ValueError):
        stats.pass_at_k(3, 2, 1)


# --- minimum detectable effect ----------------------------------------------------------------------


def test_the_minimum_detectable_effect_is_what_a_paired_test_finds_four_times_in_five() -> None:
    values = differences(*outcomes(50, 1, 0.7, 0.5))
    found = stats.minimum_detectable_effect(values)

    count, spread = len(values), values.std(ddof=1)
    critical, shift = sp.t.ppf(0.975, count - 1), found.value / spread * math.sqrt(count)
    power = sp.nct.sf(critical, count - 1, shift) + sp.nct.cdf(-critical, count - 1, shift)
    large_sample = (sp.norm.ppf(0.975) + sp.norm.ppf(0.80)) * spread / math.sqrt(count)

    assert power == pytest.approx(0.80, abs=1e-4)
    assert found.value == pytest.approx(large_sample, rel=0.05) and found.value > large_sample
    assert found.n == 50 and "power" in found.method
    assert "approximation" in found.method  # it is not the power of the test a comparison reports
    more = stats.minimum_detectable_effect(np.tile(values, 4))
    assert more.value == pytest.approx(found.value / 2, rel=0.05)  # four times the tasks, half the effect


def test_the_minimum_detectable_effect_says_when_the_sample_cannot_tell() -> None:
    same = stats.minimum_detectable_effect([1.0] * 11)
    assert same.value is None and "same difference" in (same.reason or "")
    one = stats.minimum_detectable_effect([1.0])
    assert one.value is None and "one task" in (one.reason or "")
    tiny = stats.minimum_detectable_effect([1.0, -1.0, 1.0])
    assert tiny.value is None and "100 points" in (tiny.reason or "")
    for found in (same, one, tiny):
        assert (found.reason or "").startswith(stats.NOT_ENOUGH)


# --- Pareto -----------------------------------------------------------------------------------------


def test_the_pareto_front_keeps_what_nothing_else_beats() -> None:
    points = {
        "cheap-weak": (0.4, 1.0),
        "dear-strong": (0.9, 5.0),
        "same-as-strong": (0.9, 5.0),
        "dearer-for-nothing": (0.4, 2.0),
        "worst": (0.1, 9.0),
    }
    assert stats.pareto_front(points) == ["cheap-weak", "dear-strong", "same-as-strong"]
    assert stats.pareto_front({"only": (0.0, 3.0)}) == ["only"]
    assert stats.pareto_front({}) == []


def test_the_pareto_front_agrees_with_a_sweep_over_points_sorted_by_cost() -> None:
    rng = np.random.default_rng(3)
    points = {
        f"run-{i}": (float(rate), float(cost))
        for i, (rate, cost) in enumerate(zip(rng.integers(0, 6, 40) / 5, rng.integers(1, 8, 40), strict=True))
    }
    kept, best = set(), -1.0
    for cost in sorted({cost for _, cost in points.values()}):
        top = max(rate for rate, c in points.values() if c == cost)
        if top > best:  # the best rate at this cost, and better than anything cheaper
            kept |= {name for name, point in points.items() if point == (top, cost)}
            best = top
    assert set(stats.pareto_front(points)) == kept


# --- cost of computing ------------------------------------------------------------------------------


def test_the_time_only_doubles_when_the_tasks_double() -> None:
    def seconds(tasks: int) -> float:
        a, b = outcomes(tasks, 3, 0.6, 0.5)
        strata, values = tables(a, b), differences(a, b)
        first, second = a[:, 0].tolist(), b[:, 0].tolist()
        best = math.inf
        for _ in range(3):
            start = time.perf_counter()
            stats.cmh(strata)
            stats.mcnemar(first, second)
            stats.bootstrap_mean(values, resamples=2000)
            stats.minimum_detectable_effect(values)
            stats.sign_flip(values, resamples=2000)
            best = min(best, time.perf_counter() - start)
        return best

    assert seconds(8000) < 3 * seconds(4000)
