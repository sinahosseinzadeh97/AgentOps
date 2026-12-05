"""A comparison report as plain data and as Markdown.

Both exports state what the report rests on: the dataset version and its integrity hash, each run's id
and agent configuration hash, the methods, the corrections and the seed. A value that is missing is
written as missing, with its reason, never as a number.

Names come from the database, where anybody who can create an experiment or an agent chose them. In the
Markdown they are written as text: whatever a name contains, it cannot add a link, a heading or a column.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import TypeAdapter

from agenteval.comparison import COST, DURATION, Comparison, Front, Report
from agenteval.stats import Estimate, Significance

_ADAPTER = TypeAdapter(Report)
_MARKUP = re.compile(r"([\\`*_\[\]#|~])")
_ENTITIES = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}
FRONT_TITLES = {COST: "cost", DURATION: "duration"}
COUNT_NAMES = {
    "both": "both met",
    "only_a": "only A",
    "only_b": "only B",
    "mantel_fleiss": "Mantel-Fleiss criterion",
    "differing": "tasks that differ",
}
Labels = dict[Any, str]  # run id to its label, already written as text


def to_json(report: Report) -> dict[str, Any]:
    """The report as JSON-ready data, in the shape the API returns."""
    return _ADAPTER.dump_python(report, mode="json")


def _plain(value: object) -> str:
    """A stored name or reason as one line of text, with nothing in it that Markdown would act on."""
    text = " ".join(str(value).split())
    text = re.sub(r"[&<>]", lambda found: _ENTITIES[found.group()], text)
    return _MARKUP.sub(r"\\\1", text)


def _table(headings: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    """A table. Every cell is ours or went through `_plain`, so no cell can hold a column separator."""
    lines = ["| " + " | ".join(headings) + " |", "|" + " --- |" * len(headings)]
    return lines + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows] + [""]


def _percent(value: float) -> str:
    return f"{value:.1%}"


def _points(value: float) -> str:
    return f"{value * 100:+.1f} points"


def _size(value: float) -> str:
    return f"{value * 100:.1f} points"


def _value(estimate: Estimate, show: Callable[[float], str]) -> str:
    """A value, or the words that stand in for it: never a number that was not measured."""
    if estimate.value is not None:
        return show(estimate.value)
    reason = estimate.reason or "not recorded"
    return reason if reason.startswith("unavailable") else f"unavailable ({reason})"


def _interval(estimate: Estimate, show: Callable[[float], str], *, why: bool = True) -> str:
    """An interval, or "none". `why` adds the reason; a table leaves it to the notes under it."""
    if estimate.low is None or estimate.high is None:
        return f"none ({estimate.reason})" if why and estimate.value is not None else "none"
    return f"{show(estimate.low)} to {show(estimate.high)}"


def _notes(title: str, texts: Sequence[str | None]) -> list[str]:
    """Each distinct note once, under the table whose cells it explains."""
    distinct = list(dict.fromkeys(text for text in texts if text))
    return [f"{title}: {text}." for text in distinct] + ([""] if distinct else [])


def _p(value: float | None) -> str:
    return "none" if value is None else f"{value:.3g}"


def _counts(reasons: dict[str, int]) -> str:
    return "; ".join(f"{count} × {_plain(reason)}" for reason, count in reasons.items())


def _runs(report: Report, labels: Labels) -> list[str]:
    rows = [
        (
            labels[each.run.run_id],
            f"`{each.run.run_id}`",
            _plain(each.run.agent_kind),
            _plain(each.run.agent_model or "none"),
            f"`{_plain(each.run.agent_config_hash)}`",
            _plain(each.run.agent_verification),
            _plain(each.run.experiment_state),
        )
        for each in report.runs
    ]
    headings = (
        "Run",
        "Run id",
        "Agent kind",
        "Model",
        "Configuration hash",
        "Verification",
        "Experiment state",
    )
    return ["## Runs", "", *_table(headings, rows)]


def _rates(report: Report, labels: Labels) -> list[str]:
    level = f"{report.level:.0%} interval"
    rows = [
        (
            labels[each.run.run_id],
            _value(each.rate, _percent),
            _interval(each.rate, _percent),
            f"{each.met} of {each.decided}",
            f"{each.unavailable}" + (f" ({_counts(each.reasons)})" if each.reasons else ""),
        )
        for each in report.runs
    ]
    lines = [f"## {report.metric.capitalize()} rate", ""]
    lines += _table(("Run", "Rate", level, "Met of decided", "Unavailable attempts"), rows)
    lines += _notes("Note", [each.rate.note for each in report.runs])
    rows = [
        (
            labels[each.run.run_id],
            passed.k,
            _value(passed.at_least_one, _percent),
            _interval(passed.at_least_one, _percent, why=False),
            _value(passed.every_one, _percent),
            _interval(passed.every_one, _percent, why=False),
            passed.at_least_one.n,
        )
        for each in report.runs
        for passed in each.passes
    ]
    lines += ["## pass@k and pass^k", ""]
    lines += _table(("Run", "k", "pass@k", level, "pass^k", level, "Tasks"), rows)
    estimates = [
        estimate
        for each in report.runs
        for passed in each.passes
        for estimate in (passed.at_least_one, passed.every_one)
    ]
    lines += _notes("No interval", [e.reason for e in estimates if e.value is not None and e.low is None])
    return lines + _notes("Note", [e.note for e in estimates])


def _test(
    title: str, test: Significance, corrected: tuple[float | None, float | None], report: Report
) -> list[str]:
    """One test of a comparison: its method and counts, its p-value or the reason there is none, its note."""
    detail = ", ".join(f"{COUNT_NAMES.get(name, name)} {value:g}" for name, value in test.detail.items())
    lines = [
        f"- {title}: {test.method}, n = {test.n}" + (f" ({detail})" if detail else ""),
        f"  - p-value: {_p(test.p_value)}" + (f" ({test.reason})" if test.reason else ""),
    ]
    if test.note:
        lines.append(f"  - {'Underpowered' if test.underpowered else 'What it asks'}: {test.note}")
    if test.p_value is not None:
        lines.append(
            f"  - Corrected over the {report.family} comparison{'' if report.family == 1 else 's'} of this "
            f"report: Holm {_p(corrected[0])}, Bonferroni {_p(corrected[1])}"
        )
    return lines


def _comparison(each: Comparison, labels: Labels, report: Report) -> list[str]:
    test, effect, difference = each.test, each.minimum_detectable_effect, each.difference
    lines = [
        f"### {labels[each.a]} against {labels[each.b]}",
        "",
        f"- Tasks compared: {each.tasks}; left out: {each.left_out}"
        + (f" ({_counts(each.left_out_reasons)})" if each.left_out_reasons else ""),
    ]
    if each.rate_a is not None and each.rate_b is not None:
        lines.append(f"- Rate on those tasks: A {_percent(each.rate_a)}, B {_percent(each.rate_b)}")
    lines.append(
        f"- Difference, A minus B: {_value(difference, _points)}; {report.level:.0%} interval: "
        + _interval(difference, _points)
    )
    if difference.note:
        lines.append(f"- Note on the interval: {difference.note}")
    lines += _test("Test", test, (each.p_holm, each.p_bonferroni), report)
    if each.task_level is not None:
        corrected = (each.task_level_p_holm, each.task_level_p_bonferroni)
        lines += _test("Task-level test", each.task_level, corrected, report)
    lines.append(f"- Minimum detectable effect: {_value(effect, _size)}")
    return [*lines, ""]


def _front(front: Front, labels: Labels) -> list[str]:
    def names(runs: Sequence[Any]) -> str:
        return ", ".join(labels[run] for run in runs) or "none"

    title = FRONT_TITLES[front.against]
    lines = [f"- Against {title}: on the front: {names(front.front)}; beaten: {names(front.beaten)}"]
    return lines + [f"  - no place for {labels[run]}: {reason}" for run, reason in front.unavailable.items()]


def _costs(report: Report, labels: Labels) -> list[str]:
    rows = [
        (
            labels[each.run.run_id],
            _value(each.cost_usd, lambda value: f"{value:.4f}"),
            _value(each.duration_seconds, lambda value: f"{value:.1f}"),
        )
        for each in report.runs
    ]
    lines = ["## Cost and duration", ""]
    lines += _table(("Run", "Cost per attempt, USD", "Duration per attempt, seconds"), rows)
    lines += ["Pareto fronts of the rate:", ""]
    for front in report.fronts:
        lines += _front(front, labels)
    return [*lines, ""]


def to_markdown(report: Report) -> str:
    """The report as a Markdown document. The same report always gives the same text."""
    dataset = report.dataset
    labels = {each.run.run_id: _plain(each.run.label) for each in report.runs}
    tested = sum(each.test.p_value is not None for each in report.comparisons)
    lines = [
        f"# Comparison of {len(report.runs)} runs: {report.metric}",
        "",
        f"{report.metric.capitalize()}: {report.definition}",
        "",
        "## Dataset",
        "",
        f"- Dataset version: {_plain(dataset.name)} v{dataset.version} ({_plain(dataset.state)}), "
        + f"{dataset.tasks} tasks",
        "- Integrity hash: "
        + (f"`{_plain(dataset.integrity_hash)}`" if dataset.integrity_hash else "not recorded"),
        f"- Attempts per task: {report.attempts_per_task}",
        *([f"- Judged by: {', '.join(report.judged_by)}"] if report.judged_by else []),
        "",
        *_runs(report, labels),
        *_rates(report, labels),
        "## Comparisons",
        "",
    ]
    for each in report.comparisons:
        lines += _comparison(each, labels, report)
    lines += _costs(report, labels)
    lines += ["## Methods", ""]
    lines += [f"- {name.replace('_', ' ')}: {text}" for name, text in report.methods.items()]
    lines += [
        f"- level and seed: {report.level:.0%} intervals, alpha {report.alpha:g}, {report.resamples} bootstrap "
        + f"resamples, seed {report.seed}.",
        "",
        "## Corrections",
        "",
        f"- Methods: {', '.join(name.capitalize() for name in report.corrections)}",
        f"- Family: all {report.family} comparisons of this report; {tested} of them have a p-value",
        "",
        "## What this report does not show",
        "",
        *[f"- {_plain(caveat)}" for caveat in report.caveats],  # a caveat can quote a stored name
    ]
    return "\n".join(lines) + "\n"
