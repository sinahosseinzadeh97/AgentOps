"""Comparing runs: which runs may be compared, what goes into a comparison, and what is left out of it.

A run is one agent configuration within one experiment. Runs are compared task by task, on the attempts
whose outcome is known: an attempt with no outcome is left out and counted, never treated as a failure.
The statistics are in stats.py; exporting a report is in report.py.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from agenteval import metrics, stats
from agenteval.experiments import ExperimentError
from agenteval.metrics import MetricValue
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Run

MAX_RUNS = 6  # fifteen pairs: a larger family leaves each comparison almost no power after correction
LIVE_STATES = ("draft", "running")
COST, DURATION = "cost_usd", "duration_seconds"
Attempts = Mapping[uuid.UUID, Sequence[MetricValue]]  # per task version: its attempts' outcomes, in order
Recorded = Mapping[uuid.UUID, Sequence[float | None]]  # per task version: one quantity per finished attempt


@dataclass(frozen=True)
class DatasetRef:
    """The frozen dataset version every run of the report ran on."""

    id: uuid.UUID
    name: str
    version: int
    state: str
    integrity_hash: str | None
    tasks: int


@dataclass(frozen=True)
class RunRef:
    """Which run: the experiment it belongs to and the agent configuration, by its hash."""

    run_id: uuid.UUID
    label: str
    experiment_id: uuid.UUID
    experiment_name: str
    experiment_state: str
    agent_name: str
    agent_kind: str
    agent_model: str | None
    agent_config_hash: str
    agent_verification: str


@dataclass(frozen=True)
class PassK:
    """pass@k (at least one of k attempts meets the outcome) and pass^k (all k do)."""

    k: int
    at_least_one: stats.Estimate
    every_one: stats.Estimate


@dataclass(frozen=True)
class RunSummary:
    """One run on its own. The rate is over decided attempts; the rest are counted in `unavailable`."""

    run: RunRef
    attempts: int
    met: int
    decided: int
    unavailable: int
    reasons: dict[str, int]
    rate: stats.Estimate
    passes: list[PassK]
    cost_usd: stats.Estimate
    duration_seconds: stats.Estimate
    judged_by: list[str] = field(default_factory=list)  # where this run's judged checks got their scores
    floor: float | None = None  # met over every attempt: what the rate would be had no undecided one met it


@dataclass(frozen=True)
class Comparison:
    """Run `a` against run `b` on the tasks both have a decided attempt on. The difference is a minus b."""

    a: uuid.UUID
    b: uuid.UUID
    tasks: int
    left_out: int
    left_out_reasons: dict[str, int]
    rate_a: float | None
    rate_b: float | None
    difference: stats.Estimate
    test: stats.Significance
    minimum_detectable_effect: stats.Estimate
    p_holm: float | None = None
    p_bonferroni: float | None = None
    # With repeated attempts: the sign-flip test on the per-task differences, which asks about tasks like
    # these where CMH asks about these tasks. None with one attempt per task, where `test` already does.
    task_level: stats.Significance | None = None
    task_level_p_holm: float | None = None
    task_level_p_bonferroni: float | None = None


@dataclass(frozen=True)
class Front:
    """The runs no other run beats on the rate and one cost. A run with either unrecorded has no place."""

    against: str
    front: list[uuid.UUID]
    beaten: list[uuid.UUID]
    unavailable: dict[uuid.UUID, str]


@dataclass(frozen=True)
class Report:
    """Everything a comparison says and what it rests on. The same runs and seed give the same report."""

    metric: str
    definition: str
    dataset: DatasetRef
    attempts_per_task: int
    alpha: float
    level: float
    seed: int
    resamples: int
    runs: list[RunSummary]
    comparisons: list[Comparison]
    family: int
    corrections: list[str]
    fronts: list[Front]
    methods: dict[str, str]
    caveats: list[str]
    # Where the judged checks behind this outcome got their scores, the same for every run: simulated,
    # model, human. Empty for an outcome no judge is behind.
    judged_by: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Side:
    """One run as a comparison reads it."""

    run_id: uuid.UUID
    label: str
    attempts: Attempts


def _counts(values: Sequence[MetricValue]) -> tuple[int, int]:
    """How many of one task's attempts met the outcome, and how many were decided at all."""
    decided = [value.value for value in values if value.value is not None]
    return sum(decided), len(decided)


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def pair(a: Side, b: Side, attempts_per_task: int, seed: int) -> Comparison:
    """Compare two runs task by task, on the tasks both have a decided attempt on.

    With one attempt per task the test is McNemar's; with repeated attempts it is Cochran-Mantel-Haenszel,
    one stratum per task, with the sign-flip test on the per-task differences beside it. A task either run
    has no decided attempt on is left out and counted, with why.
    """
    paired: list[tuple[int, int, int, int]] = []  # per task: A's met and decided attempts, then B's
    reasons: Counter[str] = Counter()
    left_out = 0
    for task in dict.fromkeys([*a.attempts, *b.attempts]):  # a fixed order: resampling depends on it
        of_a, of_b = a.attempts.get(task, ()), b.attempts.get(task, ())
        counts_a, counts_b = _counts(of_a), _counts(of_b)
        if counts_a[1] and counts_b[1]:
            paired.append((*counts_a, *counts_b))
            continue
        left_out += 1
        for side, values, counts in ((a, of_a, counts_a), (b, of_b, counts_b)):
            if not counts[1]:
                why = {value.reason or "not recorded" for value in values} or {
                    "it has no attempt on this task"
                }
                reasons.update(f"{side.label}: {text}" for text in why)
    rates_a = [met / decided for met, decided, _, _ in paired]
    rates_b = [met / decided for _, _, met, decided in paired]
    differences = [one - other for one, other in zip(rates_a, rates_b, strict=True)]
    difference = stats.bootstrap_mean(differences, seed=seed)
    task_level = None
    if attempts_per_task == 1:
        test = stats.mcnemar([met == 1 for met, _, _, _ in paired], [met == 1 for _, _, met, _ in paired])
    else:
        test = stats.cmh([(am, ad - am, bm, bd - bm) for am, ad, bm, bd in paired])
        task_level = stats.sign_flip(differences, seed=seed)
    return Comparison(
        a=a.run_id,
        b=b.run_id,
        tasks=len(paired),
        left_out=left_out,
        left_out_reasons=dict(sorted(reasons.items())),
        rate_a=_mean(rates_a),
        rate_b=_mean(rates_b),
        difference=replace(difference, method=f"A's rate minus B's on each task; {difference.method}"),
        test=test,
        minimum_detectable_effect=stats.minimum_detectable_effect(differences),
        task_level=task_level,
    )


def passes(attempts: Attempts, attempts_per_task: int, seed: int) -> list[PassK]:
    """pass@k and pass^k for every k the attempt budget allows, each averaged over the tasks that can say."""
    counts = [_counts(values) for values in attempts.values()]
    found = []
    for k in range(1, attempts_per_task + 1):
        usable = [(met, decided) for met, decided in counts if decided >= k]
        left = len(counts) - len(usable)
        note = (
            f"{left} of {len(counts)} tasks have fewer than {k} decided attempt{'s' if k > 1 else ''} and are left out"
            if left
            else None
        )
        estimates = []
        for name, estimator in ((f"pass@{k}", stats.pass_at_k), (f"pass^{k}", stats.pass_hat_k)):
            mean = stats.bootstrap_mean([estimator(met, decided, k) for met, decided in usable], seed=seed)
            notes = "; ".join(text for text in (note, mean.note) if text) or None
            estimates.append(
                replace(mean, method=f"{name}: unbiased estimate on each task; {mean.method}", note=notes)
            )
        found.append(PassK(k, *estimates))
    return found


def recorded_mean(recorded: Recorded, what: str, seed: int) -> stats.Estimate:
    """A quantity per finished attempt, averaged within each task and then over tasks.

    One finished attempt without it makes the whole mean unavailable: a mean over the rest would describe
    other attempts than the rate does, and a zero in its place would be a measurement nobody made.
    """
    per_task = [list(each) for each in recorded.values() if each]
    values = [value for each in per_task for value in each]
    method = f"mean recorded {what} per finished attempt"
    missing = sum(value is None for value in values)
    if not values:
        return stats.Estimate(None, 0, method, reason="unavailable: no attempt finished")
    if missing:
        reason = f"unavailable: {what} was not recorded for {missing} of {len(values)} finished attempts"
        return stats.Estimate(None, len(per_task), method, reason=reason)
    mean = stats.bootstrap_mean([sum(each) / len(each) for each in per_task], seed=seed)  # type: ignore[arg-type]
    return replace(mean, method=f"{method}, averaged within each task; {mean.method}")


def _label(run: Run) -> str:
    return f"{run.experiment.name}/{run.agent_config.name}"


def _budget(attempts: int) -> str:
    return f"{attempts} attempt{'' if attempts == 1 else 's'} per task"


def check_comparable(runs: Sequence[Run]) -> None:
    """Refuse runs that must not be compared. The error's code names the rule that refused them."""
    if len(runs) < 2:
        raise ExperimentError("too_few_runs", "a comparison needs at least two runs")
    if len(runs) > MAX_RUNS:
        raise ExperimentError("too_many_runs", f"one report compares at most {MAX_RUNS} runs")
    for first, second in combinations(runs, 2):
        one, other = _label(first), _label(second)
        if first.id == second.id:
            raise ExperimentError("same_run", f"{one} was named twice: a run is not compared with itself")
        versions = first.experiment.dataset_version, second.experiment.dataset_version
        if versions[0].id != versions[1].id:
            names = [f"{version.name} v{version.version}" for version in versions]
            raise ExperimentError(
                "different_dataset_version",
                f"{one} ran on {names[0]} and {other} on {names[1]}: "
                "runs are compared only on the same frozen dataset version",
            )
        budgets = first.experiment.attempts_per_task, second.experiment.attempts_per_task
        if budgets[0] != budgets[1]:
            raise ExperimentError(
                "different_attempt_budget",
                f"{one} has {_budget(budgets[0])} and {other} has {_budget(budgets[1])}: "
                "runs are compared only with the same attempt budget",
            )
        splits = first.experiment.split, second.experiment.split
        if splits[0] != splits[1]:
            names = [split or "every task" for split in splits]
            raise ExperimentError(
                "different_split",
                f"{one} ran on {names[0]} and {other} on {names[1]}: runs are compared only on the same tasks",
            )
        kinds = first.agent_config.kind, second.agent_config.kind
        if (kinds[0] == "real") != (kinds[1] == "real"):
            raise ExperimentError(
                "simulated_against_real",
                f"{one} is a {kinds[0]} agent and {other} is a {kinds[1]} agent: "
                "a reference or simulated agent calls no model and is never compared against a real one",
            )


def resolve_run(session: Session, reference: str) -> uuid.UUID:
    """A run named by its id, or as `experiment/agent`. A name that fits several runs is refused, not guessed."""
    try:
        wanted = [Run.id == uuid.UUID(reference)]
    except ValueError:
        # Either name may hold a slash, so every split is tried, and one reference can fit two runs.
        cuts = [index for index, character in enumerate(reference) if character == "/"]
        wanted = [
            and_(Experiment.name == reference[:cut], AgentConfig.name == reference[cut + 1 :]) for cut in cuts
        ]
    found = (
        session.scalars(select(Run.id).join(Run.experiment).join(Run.agent_config).where(or_(*wanted))).all()
        if wanted
        else []
    )
    if len(found) > 1:
        raise ExperimentError(
            "ambiguous_run", f"{reference!r} names {len(found)} runs: use the run's id instead"
        )
    if not found:
        raise ExperimentError("not_found", f"no run is named {reference!r}: use its id, or experiment/agent")
    return found[0]


def _load(session: Session, run_ids: Sequence[uuid.UUID]) -> list[Run]:
    """The runs in the order asked, each with everything a report reads, in a fixed number of queries."""
    attempts = selectinload(Run.attempts)
    statement = (
        select(Run)
        .where(Run.id.in_(set(run_ids)))
        .options(
            selectinload(Run.agent_config),
            selectinload(Run.experiment)
            .selectinload(Experiment.dataset_version)
            .selectinload(DatasetVersion.members),
            attempts.selectinload(Attempt.results),
            attempts.selectinload(Attempt.task_version),
        )
        .execution_options(populate_existing=True)
    )
    found = {run.id: run for run in session.scalars(statement)}
    for run_id in run_ids:
        if run_id not in found:
            raise ExperimentError("not_found", f"run {run_id} does not exist")
    return [found[run_id] for run_id in run_ids]


def _duration(attempt: Attempt) -> float | None:
    if attempt.started_at is None or attempt.finished_at is None:
        return None
    return (attempt.finished_at - attempt.started_at).total_seconds()


def _read(run: Run, metric: str) -> tuple[Attempts, Recorded, Recorded]:
    """A run's outcomes, costs and durations per task. Tasks are in key order, so a report is reproducible."""
    outcomes: dict[uuid.UUID, list[MetricValue]] = {}
    costs: dict[uuid.UUID, list[float | None]] = {}
    durations: dict[uuid.UUID, list[float | None]] = {}
    for attempt in sorted(run.attempts, key=lambda a: (a.task_version.task_key, a.attempt_no)):
        task = attempt.task_version_id
        outcomes.setdefault(task, []).append(metrics.attempt_metric(attempt, metric))
        finished = attempt.state == metrics.GRADED_STATE
        costs.setdefault(task, []).extend(
            [None if attempt.cost_usd is None else float(attempt.cost_usd)] if finished else []
        )
        durations.setdefault(task, []).extend([_duration(attempt)] if finished else [])
    return outcomes, costs, durations


def _summary(
    run: Run, read: tuple[Attempts, Recorded, Recorded], metric: str, budget: int, seed: int
) -> RunSummary:
    outcomes, costs, durations = read
    counted = metrics.rate(metric, [value for values in outcomes.values() for value in values])
    rate = stats.wilson(counted.met, counted.decided)
    if budget > 1 and rate.value is not None:
        rate = replace(
            rate,
            note="attempts on one task are not independent and this interval treats them as if they were, "
            "so it is too narrow; pass@1 resamples tasks instead",
        )
    experiment, agent = run.experiment, run.agent_config
    return RunSummary(
        run=RunRef(
            run_id=run.id,
            label=_label(run),
            experiment_id=experiment.id,
            experiment_name=experiment.name,
            experiment_state=experiment.state,
            agent_name=agent.name,
            agent_kind=agent.kind,
            agent_model=agent.model,
            agent_config_hash=agent.config_hash,
            agent_verification=agent.verification,
        ),
        attempts=counted.decided + counted.unavailable,
        met=counted.met,
        decided=counted.decided,
        unavailable=counted.unavailable,
        reasons=dict(sorted(counted.reasons.items())),
        rate=rate,
        passes=passes(outcomes, budget, seed),
        cost_usd=recorded_mean(costs, "cost", seed),
        duration_seconds=recorded_mean(durations, "duration", seed),
        judged_by=list(counted.judged_by),
        floor=counted.floor,
    )


def _adjusted(tests: Sequence[stats.Significance | None]) -> list[tuple[float | None, float | None]]:
    """Holm's and Bonferroni's adjusted p-value of each test of one family, or none for a test without one."""
    adjusted = stats.adjust([1.0 if test is None or test.p_value is None else test.p_value for test in tests])
    return [
        (None, None)
        if test is None or test.p_value is None
        else (adjusted["holm"][index], adjusted["bonferroni"][index])
        for index, test in enumerate(tests)
    ]


def _corrected(comparisons: Sequence[Comparison]) -> list[Comparison]:
    """Holm's and Bonferroni's corrections over every comparison of the report, for each of its tests.

    The family is the pairs that were asked for, not the pairs that could be tested: one without a p-value
    counts as one that found nothing (p = 1), and gets no adjusted value of its own. A family that shrank
    with the data would make the correction depend on the outcomes.
    """
    main = _adjusted([each.test for each in comparisons])
    task_level = _adjusted([each.task_level for each in comparisons])
    return [
        replace(
            each,
            p_holm=main[index][0],
            p_bonferroni=main[index][1],
            task_level_p_holm=task_level[index][0],
            task_level_p_bonferroni=task_level[index][1],
        )
        for index, each in enumerate(comparisons)
    ]


def _front(summaries: Sequence[RunSummary], against: str) -> Front:
    points: dict[uuid.UUID, tuple[float, float]] = {}
    unavailable: dict[uuid.UUID, str] = {}
    for summary in summaries:
        rate, cost = summary.rate, getattr(summary, against)
        if rate.value is None or cost.value is None:
            unavailable[summary.run.run_id] = (rate if rate.value is None else cost).reason or "not recorded"
        else:
            points[summary.run.run_id] = (rate.value, cost.value)
    front = stats.pareto_front(points)
    return Front(against, front, [run for run in points if run not in front], unavailable)


def _methods(budget: int) -> dict[str, str]:
    """What each number in a report is, in words. Only the test that was used is listed."""
    test = (
        {
            "mcnemar": "One attempt per task: McNemar's test on the paired outcomes. Exact (binomial on the "
            f"discordant pairs) under {stats.EXACT_BELOW} of them, chi-square from there on, no continuity correction."
        }
        if budget == 1
        else {
            "cmh": "Repeated attempts: the Cochran-Mantel-Haenszel test with one stratum per task, no continuity "
            f"correction, answered only when the Mantel-Fleiss criterion exceeds {stats.MANTEL_FLEISS:g}. It takes "
            "the tasks as given and each attempt as an independent try: it asks whether the agents differ on "
            "these tasks, not whether a difference would hold on others.",
            "task_level": "Beside it, a sign-flip permutation test on the per-task differences, which takes the "
            "tasks as the sample: it asks whether the mean difference could come from differences that fall either "
            f"way by chance. Exact while every assignment of signs can be counted (up to {stats.RESAMPLES}), drawn "
            "with the report's seed beyond that. Attempts on one task enter once, as its rate, so copies of a "
            "deterministic agent's attempt add nothing. The two can disagree: agents that differ task by task "
            "without differing on average are different for CMH and not for this test.",
        }
    )
    return {
        "rate": "Met over decided attempts, with a Wilson score interval. An attempt whose outcome is "
        "unavailable is left out of the rate and counted beside it.",
        "difference": "The mean over tasks of A's rate minus B's on that task, on the tasks both runs have a "
        "decided attempt on, with a percentile bootstrap interval that resamples whole tasks. Under "
        f"{stats.FEW_TASKS} tasks that interval is too narrow, and it is never the test.",
        **test,
        "corrections": "Holm's and Bonferroni's corrections over every comparison of this report, for each test "
        "separately. A comparison without a p-value counts in the family as one that found nothing.",
        "pass_k": "pass@k is the chance that at least one of k attempts meets the outcome, pass^k that all k do: "
        "unbiased estimates on each task, averaged over tasks, with a bootstrap interval that resamples tasks.",
        "minimum_detectable_effect": "An approximation of the smallest true difference a sample like this one "
        f"finds with probability {stats.POWER:g} at two-sided alpha {stats.ALPHA:g}: the paired t-test's power on "
        "the per-task differences. It is not the power of the test reported, and it takes the observed spread as true.",
        "pareto": "A run is on a front when no other run has at least its rate at no more than its cost (or "
        "duration) and is better on one of the two. Point values only: the intervals are not used.",
    }


def _judging_caveats(judged_by: Sequence[str]) -> list[str]:
    caveats = []
    if "simulated" in judged_by:
        caveats.append(
            "The judged checks behind this outcome were scored by a simulated judge: fixed keyword rules, "
            "not a reading of any change. The numbers show that the judge engine runs. No real judge ruled."
        )
    if "human" in judged_by:
        caveats.append("Some judged checks behind this outcome were set by a person's override.")
    return caveats


def _undecided(summaries: Sequence[RunSummary], metric: str) -> list[str]:
    """What a rate over decided attempts can hide: an attempt nobody could decide is not in it."""
    caveats = []
    for each in summaries:
        if each.unavailable and each.floor is not None:
            caveats.append(
                f"{each.run.label}: {each.unavailable} of {each.attempts} attempts have no decided {metric}. "
                f"Its rate is over the decided ones only; had none of the others met it, the rate would be "
                f"{each.floor:.0%}. What makes an attempt undecidable can be the agent's own doing, such as "
                "evidence no judge can be given."
            )
    return caveats


def _caveats(runs: Sequence[Run], dataset: DatasetVersion, budget: int) -> list[str]:
    caveats = []
    if any(run.agent_config.kind != "real" for run in runs):
        caveats.append(
            "These runs are of reference or simulated agents, which call no model and are deterministic. "
            "The numbers show that the method runs; they are no evidence about any real agent."
        )
    for experiment in {run.experiment.id: run.experiment for run in runs}.values():
        if experiment.state in LIVE_STATES:
            caveats.append(
                f"Experiment {experiment.name} is {experiment.state}: attempts not graded yet are counted as "
                "unavailable, and a comparison read before the end and again after it is not one test."
            )
    if budget == 1:
        caveats.append(
            "With one attempt per task an agent's own variation from try to try is not measured: "
            "a task it solved here it might miss on another try."
        )
    elif any(run.agent_config.kind != "real" for run in runs):
        caveats.append(
            "Repeated attempts of a deterministic agent are copies of one attempt. CMH counts them as "
            "independent tries, so its p-value overstates what these runs show; the task-level test does not."
        )
    caveats.append(
        f"The {len(dataset.members)} tasks are treated as a sample of the tasks one cares about. "
        "A result on them does not carry over to other repositories or kinds of task."
    )
    caveats.append(
        "A p-value above the threshold is not a finding that two agents are equal: the minimum detectable "
        "effect says how large a difference this sample could have missed."
    )
    return caveats


def compare(
    session: Session, run_ids: Sequence[uuid.UUID], metric: str = metrics.SOLVED, seed: int = stats.SEED
) -> Report:
    """Compare two or more runs on one outcome, every pair of them, after the guard has let them through."""
    if len(run_ids) < 2:
        raise ExperimentError("too_few_runs", "a comparison needs at least two runs")
    if metric not in metrics.DEFINITIONS:
        raise ExperimentError("unknown_metric", f"{metric!r} is not one of {', '.join(metrics.DEFINITIONS)}")
    if not 0 <= seed <= stats.MAX_SEED:
        raise ExperimentError("invalid_seed", f"the seed must be between 0 and {stats.MAX_SEED}, not {seed}")
    runs = _load(session, run_ids)
    check_comparable(runs)
    experiment = runs[0].experiment
    dataset, budget = experiment.dataset_version, experiment.attempts_per_task
    read = [_read(run, metric) for run in runs]
    summaries = [_summary(run, each, metric, budget, seed) for run, each in zip(runs, read, strict=True)]
    # A run no judge has scored yet decides nothing on this outcome: it is unavailable in the report.
    judged = [each.judged_by for each in summaries if each.judged_by] or [[]]
    if any(sources != judged[0] for sources in judged):
        named = "; ".join(
            f"{each.run.label}: {', '.join(each.judged_by) or 'no judge'}" for each in summaries
        )
        raise ExperimentError(
            "different_judges",
            f"the judged checks behind {metric} were not scored the same way in every run ({named}): a "
            "result a simulated judge gave is never compared with one a model or a person gave",
        )
    sides = [Side(run.id, _label(run), each[0]) for run, each in zip(runs, read, strict=True)]
    comparisons = _corrected([pair(a, b, budget, seed) for a, b in combinations(sides, 2)])
    return Report(
        metric=metric,
        definition=metrics.DEFINITIONS[metric],
        dataset=DatasetRef(
            dataset.id,
            dataset.name,
            dataset.version,
            dataset.state,
            dataset.integrity_hash,
            len(dataset.members),
        ),
        attempts_per_task=budget,
        alpha=stats.ALPHA,
        level=stats.LEVEL,
        seed=seed,
        resamples=stats.RESAMPLES,
        runs=summaries,
        comparisons=comparisons,
        family=len(comparisons),
        corrections=list(stats.CORRECTIONS),
        fronts=[_front(summaries, against) for against in (COST, DURATION)],
        methods=_methods(budget),
        caveats=[
            *_judging_caveats(judged[0]),
            *_undecided(summaries, metric),
            *_caveats(runs, dataset, budget),
        ],
        judged_by=judged[0],
    )
