"""The demo benchmark as a whole: what every task must carry, and what no instruction may give away."""

import json
import tomllib
from pathlib import Path

import pytest

from agenteval.builder import EVALUATORS
from agenteval.config import REPO_ROOT
from agenteval.task_spec import CATEGORIES, SPLITS

TASKS = sorted(path.parent for path in (REPO_ROOT / "demo/tasks").glob("*/task.toml"))
PRIMARY = "fixes-the-bug"
MIN_LEAK_LENGTH = 24  # shorter added lines (a bare `return`, a blank) say nothing about the fix


def _relai(task: Path) -> dict:
    return tomllib.loads((task / "task.toml").read_text())["metadata"]["relai"]


def _controls(task: Path) -> dict[str, dict[str, float]]:
    listed = json.loads((task / "controls/controls.json").read_text())["controls"]
    return {control["id"]: control["expect"] for control in listed}


def test_the_benchmark_has_at_least_ten_tasks_across_every_failure_category_and_both_splits() -> None:
    assert len(TASKS) >= 10
    assert {_relai(task)["coding"]["category"] for task in TASKS} == set(CATEGORIES)
    splits = [_relai(task)["split"] for task in TASKS]
    assert set(splits) == set(SPLITS)
    assert splits.count("held-out") >= 3 and splits.count("development") > splits.count("held-out")


def test_the_held_out_tasks_do_not_introduce_a_category_the_development_set_never_shows() -> None:
    """Tuning on development and measuring on held-out only makes sense if they test the same kinds of thing."""
    by_split: dict[str, set[str]] = {split: set() for split in SPLITS}
    for task in TASKS:
        by_split[_relai(task)["split"]].add(_relai(task)["coding"]["category"])
    assert by_split["held-out"] <= by_split["development"]


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
def test_every_task_has_an_alternative_fix_a_wrong_fix_and_a_regression_control(task: Path) -> None:
    controls = _controls(task)
    assert controls["alt-fix"] == dict.fromkeys(EVALUATORS, 1)  # a different correct design scores full marks
    assert controls["wrong-fix"][PRIMARY] == 0  # a plausible wrong one does not
    assert controls["regression"] == {"no-regressions": 0}  # and a break is caught by an existing test
    negative = [name for name, expect in controls.items() if 0 in expect.values()]
    assert len(negative) >= 2


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
def test_an_instruction_never_gives_the_answer_away(task: Path) -> None:
    instruction = (task / "instruction.md").read_text()
    coding = _relai(task)["coding"]
    assert coding["fix_commit"][:7] not in instruction
    hidden = json.loads((task / "tests/params.json").read_text())["hidden_tests"]["files"]
    for stored, installed in hidden.items():
        assert Path(stored).name not in instruction and Path(installed).name not in instruction
    added = [
        line[1:].strip()
        for line in (task / "solution/reference.patch").read_text().splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    leaked = [line for line in added if len(line) >= MIN_LEAK_LENGTH and line in instruction]
    assert leaked == []


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
def test_a_task_s_declared_split_and_category_are_ones_the_platform_knows(task: Path) -> None:
    relai = _relai(task)
    assert relai["split"] in SPLITS and relai["coding"]["category"] in CATEGORIES
    assert relai["id"] == task.name and relai["coding"]["primary"] == PRIMARY
