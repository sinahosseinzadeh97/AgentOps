"""Statistics for comparing agents, over scipy and statsmodels.

Every function answers with what its number rests on: the n, the method, and an interval or a p-value.
When a method's assumptions do not hold it answers "not enough data" with the reason, never a number.
Nothing here reads the database: the inputs are counts and one value per task.

The task is the unit throughout. Attempts on one task are not independent of each other, and two agents
are compared task by task, because most of what decides an outcome is the task itself.

What these numbers do not show is in docs/adr/0011-statistics.md.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy import stats as scipy_stats
from statsmodels.stats.contingency_tables import StratifiedTable
from statsmodels.stats.contingency_tables import mcnemar as mcnemar_test
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.power import TTestPower
from statsmodels.stats.proportion import proportion_confint

ALPHA = 0.05
LEVEL = 1 - ALPHA  # the confidence level of every interval
POWER = 0.80
SEED = 20261204  # the default; whatever seed was used is recorded in the result
MAX_SEED = 2**32 - 1
RESAMPLES = 10_000
BATCH = 1000  # resamples drawn at once: bounds memory at BATCH x tasks numbers
FEW_TASKS = 30  # under this a percentile interval is too narrow: 87% for a claimed 95% at 11 tasks (ADR 0011)
EXACT_BELOW = 25  # discordant pairs under which McNemar's test is the exact binomial one
MANTEL_FLEISS = 5.0  # what the Mantel-Fleiss criterion must exceed for CMH's chi-square to be trusted
CORRECTIONS = ("holm", "bonferroni")
NOT_ENOUGH = "not enough data"

Table = tuple[int, int, int, int]  # one task: A's met and unmet attempts, then B's
CMH_SCOPE = (
    "this asks whether the agents differ on these tasks, counting each attempt as an independent try. "
    "Agents that differ task by task without differing on average are found different far more often "
    "than the level, so it does not say a difference would hold on other tasks: the task-level test and the "
    "interval speak to that"
)
TASK_SCOPE = (
    "this asks whether the mean difference over tasks could come from differences that fall either way by "
    "chance, the tasks being the sample: it speaks to tasks like these, and several attempts on one task "
    "count once, as that task's rate"
)


@dataclass(frozen=True)
class Estimate:
    """A number with what it rests on.

    `reason` says why the value, or its interval, is missing. `note` warns about a value that is there.
    """

    value: float | None
    n: int
    method: str
    low: float | None = None
    high: float | None = None
    level: float | None = None
    reason: str | None = None
    note: str | None = None
    seed: int | None = None


@dataclass(frozen=True)
class Significance:
    """One test of "these two agents do not differ". `p_value` is None exactly when `reason` says why.

    `note` says what the p-value does not mean. Read it before the number.
    """

    name: str
    method: str
    n: int
    p_value: float | None = None
    statistic: float | None = None
    reason: str | None = None
    note: str | None = None
    detail: dict[str, float] = field(default_factory=dict)
    underpowered: bool = False  # the test could not have reached ALPHA on this sample, whatever the outcomes
    seed: int | None = None  # set when the p-value was drawn, not counted


def _too_few_tasks(tasks: int) -> str | None:
    if tasks == 0:
        return "no task has a decided attempt from both agents"
    if tasks == 1:
        return "one task cannot tell the agents apart from that task's own difficulty"
    return None


def wilson(met: int, decided: int, level: float = LEVEL) -> Estimate:
    """A rate with its Wilson score interval, which stays within 0 and 1 and is not empty at 0 of n or n of n."""
    if not 0 <= met <= decided:
        raise ValueError(f"{met} of {decided} is not a count")
    method = "Wilson score interval"
    if decided == 0:
        return Estimate(None, 0, method, reason=f"{NOT_ENOUGH}: nothing was decided")
    low, high = proportion_confint(met, decided, alpha=1 - level, method="wilson")
    return Estimate(met / decided, decided, method, max(0.0, float(low)), min(1.0, float(high)), level)


def mcnemar(a: Sequence[bool], b: Sequence[bool]) -> Significance:
    """McNemar's test on paired outcomes: `a[i]` and `b[i]` are two agents' results on the same task.

    Only the tasks the agents disagree on carry information. With fewer than EXACT_BELOW of them the
    p-value is the exact binomial one, otherwise the chi-square approximation. No continuity correction:
    the exact test covers the small samples, and statsmodels' correction is wrong for an even split.
    """
    if len(a) != len(b):
        raise ValueError("paired outcomes need one entry per task from each agent")
    first, second = np.asarray(a, dtype=bool), np.asarray(b, dtype=bool)
    both, only_a = int((first & second).sum()), int((first & ~second).sum())
    only_b, neither = int((~first & second).sum()), int((~first & ~second).sum())
    tasks, discordant = len(first), only_a + only_b
    exact = discordant < EXACT_BELOW
    method = (
        "McNemar's exact test (binomial on the discordant pairs)"
        if exact
        else "McNemar's chi-square test, no continuity correction"
    )
    detail: dict[str, float] = {"both": both, "only_a": only_a, "only_b": only_b, "neither": neither}
    reason = _too_few_tasks(tasks)
    if reason is None and discordant == 0:
        reason = f"no discordant pairs: the two agents had the same outcome on all {tasks} tasks"
    if reason:
        return Significance("mcnemar", method, tasks, reason=f"{NOT_ENOUGH}: {reason}", detail=detail)
    result = mcnemar_test([[both, only_a], [only_b, neither]], exact=exact, correction=False)
    floor = 2 * 0.5**discordant  # every discordant pair going one way
    underpowered = exact and floor > ALPHA
    note = (
        f"with {discordant} discordant pairs the smallest possible p-value is {floor:.3g}"
        if underpowered
        else None
    )
    return Significance(
        "mcnemar",
        method,
        tasks,
        float(result.pvalue),
        float(result.statistic),
        note=note,
        detail=detail,
        underpowered=underpowered,
    )


def cmh(tables: Sequence[Table]) -> Significance:
    """Cochran-Mantel-Haenszel: do two agents differ, given several attempts each on the same tasks?

    Each task is one stratum, compared within itself, so a hard task counts against neither agent. Its
    null is "the same chance on every one of these tasks": it takes the tasks as given and each attempt as
    an independent try, and holds its level only then (see CMH_SCOPE). There is no exact form here, so the
    chi-square approximation is used only where the Mantel-Fleiss criterion says it can be trusted. Every stratum needs a decided attempt from both agents: leave out the tasks
    that have none before calling, and count them.
    """
    method = (
        "Cochran-Mantel-Haenszel test stratified by task, the tasks taken as given, no continuity correction"
    )
    counts = np.asarray(tables, dtype=float).reshape(-1, 4)
    if (counts < 0).any():
        raise ValueError("a count of attempts cannot be negative")
    strata = len(counts)

    def short(reason: str, **detail: float) -> Significance:
        return Significance("cmh", method, strata, reason=f"{NOT_ENOUGH}: {reason}", detail=detail)

    reason = _too_few_tasks(strata)
    if reason:
        return short(reason)
    a_met, a_unmet, b_met, b_unmet = counts.T
    n_a, n_b = a_met + a_unmet, b_met + b_unmet
    empty = int(((n_a == 0) | (n_b == 0)).sum())
    if empty:
        return short(
            f"{empty} of the {strata} strata are empty: a task one agent has no decided attempt on has nothing to compare"
        )
    met, total = a_met + b_met, n_a + n_b
    expected = n_a * met / total
    lowest, highest = np.maximum(0, met - n_b), np.minimum(n_a, met)
    criterion = float(min((expected - lowest).sum(), (highest - expected).sum()))
    detail: dict[str, float] = {"strata": strata, "mantel_fleiss": criterion}
    if criterion < 1e-9:
        return short(
            "on every task all attempts of both agents ended the same way, so no task can show a difference",
            **detail,
        )
    if criterion <= MANTEL_FLEISS:
        return short(
            f"the chi-square approximation cannot be trusted here: the Mantel-Fleiss criterion is "
            f"{criterion:.2f} and must exceed {MANTEL_FLEISS:g}",
            **detail,
        )
    result = StratifiedTable(counts.T.reshape(2, 2, strata)).test_null_odds(correction=False)
    return Significance(
        "cmh", method, strata, float(result.pvalue), float(result.statistic), note=CMH_SCOPE, detail=detail
    )


def sign_flip(differences: Sequence[float], *, seed: int = SEED, resamples: int = RESAMPLES) -> Significance:
    """A sign-flip permutation test on one difference per task: A's rate on the task minus B's.

    If neither run is better, a task's difference is as likely to fall one way as the other. So every
    difference is given either sign, in every way, and the p-value is the share of ways whose mean is at
    least as far from zero as the one observed. The task is the unit: several attempts on a task enter
    once, as its rate, so copies of an attempt add nothing, and agents that differ task by task without
    differing on average are not found different more often than the level (see TASK_SCOPE). With one
    attempt per task this is McNemar's exact test.

    Exact while every assignment can be counted (2**m of them for m tasks that differ, up to `resamples`);
    beyond that `resamples` assignments are drawn with `seed`, which the result then records.
    """
    data = np.asarray(differences, dtype=float)
    if not np.isfinite(data).all():
        raise ValueError("a difference between two rates is a finite number")
    tasks = len(data)
    differing = data[data != 0]  # a task with no difference keeps its value under either sign
    count = len(differing)
    exact = 2**count <= resamples
    method = "sign-flip permutation test on the per-task differences, " + (
        "exact: every assignment of signs counted"
        if exact
        else f"Monte Carlo: {resamples} draws, seed {seed}"
    )
    detail: dict[str, float] = {
        "differing": count,
        **({"assignments": 2**count} if exact else {"resamples": resamples}),
    }
    reason = _too_few_tasks(tasks)
    if reason is None and count == 0:
        reason = f"the two runs had the same rate on all {tasks} tasks, so no sign could change anything"
    if reason:
        return Significance("sign-flip", method, tasks, reason=f"{NOT_ENOUGH}: {reason}", detail=detail)
    if count == 1:
        p_value = 1.0  # two assignments, equally far from zero; scipy takes no sample of one
    else:
        found = scipy_stats.permutation_test(
            (differing,),
            lambda sample, axis: np.sum(sample, axis=axis),
            permutation_type="samples",
            vectorized=True,
            n_resamples=resamples,
            batch=BATCH,
            alternative="two-sided",
            rng=seed,
        )
        p_value = float(found.pvalue)
    floor = 2 * 0.5**count  # every differing task falling the same way
    underpowered = exact and floor > ALPHA
    note = TASK_SCOPE + (
        f"; with {count} differing task{'' if count == 1 else 's'} the smallest possible p-value is {floor:.3g}"
        if underpowered
        else ""
    )
    return Significance(
        "sign-flip",
        method,
        tasks,
        p_value,
        float(data.mean()),
        note=note,
        detail=detail,
        underpowered=underpowered,
        seed=None if exact else seed,
    )


def bootstrap_mean(
    values: Sequence[float], *, seed: int = SEED, resamples: int = RESAMPLES, level: float = LEVEL
) -> Estimate:
    """The mean of one value per task, with a percentile bootstrap interval that resamples tasks.

    Whole tasks are resampled, each with all of its attempts, because attempts on one task move together.
    A sample with no spread gets no interval: resampling it would return a zero-width one, which claims a
    certainty the sample cannot give. Under FEW_TASKS tasks the interval is there but too narrow, and its
    note says so.
    """
    data = np.asarray(values, dtype=float)
    tasks = len(data)
    method = f"mean over tasks; percentile bootstrap resampling tasks, {resamples} resamples, seed {seed}"
    if tasks == 0:
        return Estimate(None, 0, method, reason=f"{NOT_ENOUGH}: no task has a value", seed=seed)
    value = float(data.mean())
    reason = None
    if tasks == 1:
        reason = "one task gives resampling nothing to vary"
    elif np.ptp(data) == 0:
        reason = f"all {tasks} tasks have the same value, so resampling them shows no spread"
    if reason:
        return Estimate(value, tasks, method, reason=f"{NOT_ENOUGH} for an interval: {reason}", seed=seed)
    found = scipy_stats.bootstrap(
        (data,),
        np.mean,
        n_resamples=resamples,
        confidence_level=level,
        method="percentile",
        vectorized=True,
        batch=BATCH,
        rng=seed,
    )
    low, high = found.confidence_interval
    note = (
        f"with {tasks} tasks this interval is too narrow: a percentile bootstrap covers the truth less often "
        f"than {level:.0%} on so few, and an interval that excludes zero is not a test"
        if tasks < FEW_TASKS
        else None
    )
    return Estimate(value, tasks, method, float(low), float(high), level, note=note, seed=seed)


def adjust(p_values: Sequence[float]) -> dict[str, list[float]]:
    """Holm's and Bonferroni's corrections of one family of p-values, in the order given."""
    if not p_values:
        return {name: [] for name in CORRECTIONS}
    return {name: [float(p) for p in multipletests(list(p_values), method=name)[1]] for name in CORRECTIONS}


def _check_attempts(met: int, decided: int, k: int) -> None:
    if not 0 <= met <= decided or k < 1:
        raise ValueError(f"{met} of {decided} attempts with k={k} is not a count")


def pass_at_k(met: int, decided: int, k: int) -> float | None:
    """The chance that at least one of k attempts meets the outcome, from `decided` attempts on one task.

    The unbiased estimate (Chen et al., 2021): the share of k-attempt draws that hold a success. None when
    fewer than k attempts were decided: unavailable, not zero.
    """
    _check_attempts(met, decided, k)
    return None if decided < k else 1 - math.comb(decided - met, k) / math.comb(decided, k)


def pass_hat_k(met: int, decided: int, k: int) -> float | None:
    """The chance that all of k attempts meet the outcome (pass^k, Yao et al., 2024): reliability, not reach."""
    _check_attempts(met, decided, k)
    return None if decided < k else math.comb(met, k) / math.comb(decided, k)


def minimum_detectable_effect(
    differences: Sequence[float], alpha: float = ALPHA, power: float = POWER
) -> Estimate:
    """Roughly the smallest true difference a sample like this one could be expected to find.

    An approximation, and not the power of the test a comparison reports: it is the paired t-test's power
    calculation on the per-task differences, which take few distinct values, and it takes their observed
    spread as the true one. It describes what the sample could have shown.
    """
    data = np.asarray(differences, dtype=float)
    tasks = len(data)
    method = f"approximation: paired t-test power on the per-task differences, two-sided alpha {alpha:g}, power {power:g}"
    reason = _too_few_tasks(tasks)
    if reason is None and np.ptp(data) == 0:
        reason = (
            f"all {tasks} tasks show the same difference, so the sample says nothing about how much it varies"
        )
    if reason is None:
        effect = TTestPower().solve_power(
            effect_size=None, nobs=tasks, alpha=alpha, power=power, alternative="two-sided"
        )
        smallest = float(effect) * float(data.std(ddof=1))
        if math.isfinite(smallest) and smallest <= 1:
            return Estimate(smallest, tasks, method)
        reason = f"with {tasks} tasks even a difference of 100 points would be found less than {power:.0%} of the time"
    return Estimate(None, tasks, method, reason=f"{NOT_ENOUGH}: {reason}")


def pareto_front[Name](points: Mapping[Name, tuple[float, float]]) -> list[Name]:
    """The names nothing else beats, in the order given. A point is (benefit, cost): more of the first and
    less of the second is better.

    One point beats another when it is at least as good on both and better on one, so equal points stay together.
    """

    def beats(one: tuple[float, float], other: tuple[float, float]) -> bool:
        return one[0] >= other[0] and one[1] <= other[1] and one != other

    return [name for name, point in points.items() if not any(beats(o, point) for o in points.values())]
