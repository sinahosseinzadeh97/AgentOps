"""The fixture matrix on real containers: every task, run with every known change, scores what it must.

For each task of the demo benchmark the whole pipeline (queue, worker, Harbor, verifier) runs the
reference fix, no change at all, a different correct fix, a plausible wrong fix and the real fix
plus a regression. A benchmark is only worth measuring agents with if it tells these apart.

Run with `make e2e`. Needs a running Docker daemon and the pinned Harbor in .tools/harbor.
"""

import json
import shutil
import subprocess
import threading
import time
import tomllib
import uuid
from pathlib import Path

import pytest
from conftest import PLAIN_AGENTS, approve
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval import worker
from agenteval.api import app
from agenteval.builder import EVALUATORS, build_demo_repo
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import session_scope
from agenteval.experiments import create_experiment, start_experiment
from agenteval.models import AgentConfig, Experiment
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task

pytestmark = pytest.mark.docker
TASKS = sorted(path.parent for path in (REPO_ROOT / "demo/tasks").glob("*/task.toml"))
TAX = REPO_ROOT / "demo/tasks/ledgerly--tax-rounding-half-up"
MATRIX_TIMEOUT_SECONDS = 1800


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False)


def _expected(agent: str, task: Path) -> dict[str, float]:
    """The scores this agent must get on this task. Checks a control does not name are not constrained."""
    if agent == "oracle":
        return dict.fromkeys(EVALUATORS, 1.0)  # the reference fix
    if agent == "nop":
        return {"fixes-the-bug": 0.0, "tests-untouched": 1.0, "in-scope": 1.0}  # nothing changed
    controls = json.loads((task / "controls/controls.json").read_text())["controls"]
    return next(c["expect"] for c in controls if c["id"] == agent.removeprefix("fixture-"))


def test_every_task_tells_the_reference_alternative_wrong_and_regressing_changes_apart(
    session: Session, agents: dict[str, AgentConfig]
) -> None:
    versions = [import_task(session, task, get_settings()) for task in TASKS]
    for version in versions:
        approve(session, version)
    dataset = create_dataset_version(session, "matrix", versions)
    freeze_dataset(session, dataset)
    experiment = create_experiment(
        session, "matrix", dataset.id, [agents[name].id for name in PLAIN_AGENTS], 1
    )
    start_experiment(session, experiment.id)
    session.commit()

    stop = threading.Event()
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + MATRIX_TIMEOUT_SECONDS
        while True:
            with session_scope() as other:
                state = other.scalar(select(Experiment.state).where(Experiment.id == experiment.id))
            if state != "running":
                break
            assert time.monotonic() < deadline, "the matrix did not finish in time"
            time.sleep(2)
    finally:
        stop.set()
        thread.join(timeout=300)

    detail = TestClient(app).get(f"/experiments/{experiment.id}").json()
    assert detail["state"] == "complete"
    assert {run["agent"]["name"] for run in detail["runs"]} == {
        "oracle", "nop", "fixture-alt-fix", "fixture-wrong-fix", "fixture-regression",
    }  # fmt: skip
    wrong = []
    for run in detail["runs"]:
        agent = run["agent"]["name"]
        assert len(run["attempts"]) == len(TASKS)
        for attempt in run["attempts"]:
            want = _expected(agent, REPO_ROOT / "demo/tasks" / attempt["task_key"])
            got = {check: attempt["scores"][check] for check in want}
            if (
                got != want
                or attempt["state"] != "finished"
                or attempt["network_enforcement"] != "none-overlay"
            ):
                wrong.append((attempt["task_key"], agent, attempt["state"], got, want))
    assert wrong == []
    solved = {run["agent"]["name"]: (run["solved"], run["graded"]) for run in detail["runs"]}
    assert solved == {
        "oracle": (len(TASKS), len(TASKS)),
        "fixture-alt-fix": (len(TASKS), len(TASKS)),
        "nop": (0, len(TASKS)),
        "fixture-wrong-fix": (0, len(TASKS)),
        "fixture-regression": (0, len(TASKS)),
    }
    assert _docker("ps", "-aq", "--filter", "name=ledgerly--").stdout.split() == []


def _build(context: Path) -> subprocess.CompletedProcess[str]:
    """Build a task's environment under a tag that is ours alone, and remove the image again."""
    tag = f"aes-leak-guard-test:{uuid.uuid4().hex[:12]}"
    try:
        return _docker("build", "-t", tag, "-f", str(context / "Dockerfile"), str(context))
    finally:
        _docker("rmi", tag)


def test_the_image_refuses_to_build_when_the_fix_is_in_the_workspace_s_git_objects(tmp_path: Path) -> None:
    """The last line of defence against a leaked fix: independent of the builder and of upstream's checker."""
    relai = tomllib.loads((TAX / "task.toml").read_text())["metadata"]["relai"]["coding"]
    start, fix = relai["start_commit"], relai["fix_commit"]
    context = tmp_path / "environment"
    shutil.copytree(TAX / "environment", context)
    assert _build(context).returncode == 0  # the task as built is accepted

    # Same HEAD, but the bundle also carries a second branch that points at the fix.
    source = build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "ledgerly")
    git = ["git", "-C", str(source)]
    subprocess.run([*git, "checkout", "-q", "--detach", fix], check=True)
    subprocess.run([*git, "branch", "-f", "main", start], check=True)
    subprocess.run([*git, "branch", "-f", "later", fix], check=True)
    subprocess.run(
        [*git, "bundle", "create", str(context / "repo.bundle"), "main", "later"],
        check=True,
        capture_output=True,
    )

    poisoned = _build(context)
    assert poisoned.returncode != 0
    assert "cat-file -e" in poisoned.stdout + poisoned.stderr  # it was the leak guard that stopped it
