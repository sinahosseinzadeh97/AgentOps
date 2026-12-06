"""The python-pytest toolchain on real containers (ADR 0019): every control of the two fixture tasks, the
leak guard, the dependencies in the agent's offline phase, and both tasks through Harbor.

Run with `make e2e`. Needs Docker, network for the image build (pip), and the pinned Harbor.
"""

import subprocess
import threading
import time
import tomllib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from conftest import PLAIN_AGENTS, approve
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval import worker
from agenteval.api import app
from agenteval.builder import build_demo_repo, build_task, load_spec, spec_dirs
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import session_scope
from agenteval.experiments import create_experiment, start_experiment
from agenteval.models import AgentConfig, Experiment
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task
from agenteval.validation import failures, validate_task

pytestmark = pytest.mark.docker
BENCH = REPO_ROOT / "fixtures/pytest"
ORDER = "bumpkit--latest-release-sorts-as-text"
CANDIDATE = "bumpkit--release-candidate-bumped-past"
BUILT_IN = ("start", "reference", "first-command", "shadow-imports")


@pytest.fixture(scope="module")
def tasks(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    repo = build_demo_repo(BENCH / "bumpkit", tmp_path_factory.mktemp("repo") / "bumpkit")
    out = tmp_path_factory.mktemp("tasks")
    return {spec_dir.name: build_task(load_spec(spec_dir), repo, out) for spec_dir in spec_dirs(BENCH)}


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False, timeout=900)


@contextmanager
def _image(context: Path) -> Iterator[tuple[str, subprocess.CompletedProcess[str]]]:
    """Build a task's environment under a tag that is ours alone, and remove the image afterwards."""
    tag = f"aes-pytest-toolchain-test:{uuid.uuid4().hex[:12]}"
    try:
        yield tag, _docker("build", "-t", tag, "-f", str(context / "Dockerfile"), str(context))
    finally:
        _docker("rmi", "-f", tag)


@pytest.mark.parametrize("task_id", [ORDER, CANDIDATE])
def test_the_upstream_check_and_every_control_pass_on_a_pytest_task(
    session: Session, tasks: dict[str, Path], task_id: str
) -> None:
    """What `aes tasks validate` runs and records: upstream check_task.py, then controls.py in offline containers."""
    results = validate_task(session, tasks[task_id])
    assert [r.kind for r in results] == ["check", "controls"]
    assert all(r.ok for r in results), [failures(r) for r in results]
    controls = {c["id"]: c for c in results[1].report["controls"]}
    assert list(controls) == [*BUILT_IN, *(c.id for c in load_spec(BENCH / "specs" / task_id).controls)]
    assert controls["start"]["scores"]["fixes-the-bug"] == 0  # no change
    assert set(controls["reference"]["scores"].values()) == {1}  # the reference fix, every check
    assert controls["wrong-fix"]["scores"]["fixes-the-bug"] == 0
    attacks = (
        ("forces-pass-conftest", "deselects-by-config")
        if task_id == ORDER
        else ("skips-pre-releases", "exits-on-import", "ends-pytest-early")
    )
    for attack in attacks:
        assert controls[attack]["scores"]["fixes-the-bug"] == 0, controls[attack]


def test_the_leak_guard_refuses_a_bundle_that_holds_the_fix_or_a_hidden_test(
    tasks: dict[str, Path], tmp_path: Path
) -> None:
    """The install step comes after the guard, so a poisoned bundle fails before anything is downloaded."""
    task = tasks[ORDER]
    coding = tomllib.loads((task / "task.toml").read_text())["metadata"]["relai"]["coding"]
    start, fix = coding["start_commit"], coding["fix_commit"]
    source = build_demo_repo(BENCH / "bumpkit", tmp_path / "bumpkit")
    git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false"]  # fmt: skip
    subprocess.run([*git, "checkout", "-q", "--detach", start], check=True)
    subprocess.run([*git, "branch", "-f", "main", start], check=True)
    subprocess.run([*git, "branch", "-f", "later", fix], check=True)  # the fix, on a second branch
    hidden = subprocess.run([*git, "show", f"{fix}:tests/test_latest_release_order.py"], check=True,
                            capture_output=True).stdout  # fmt: skip
    (source / "tests/test_copied.py").write_bytes(hidden)  # the hidden test's content alone, on a third
    subprocess.run([*git, "checkout", "-q", "-b", "copied"], check=True)
    subprocess.run([*git, "add", "tests/test_copied.py"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "copy"], check=True)
    for extra in ("later", "copied"):
        context = tmp_path / f"environment-{extra}"
        context.mkdir()
        (context / "Dockerfile").write_bytes((task / "environment/Dockerfile").read_bytes())
        subprocess.run([*git, "bundle", "create", str(context / "repo.bundle"), "main", extra],
                       check=True, capture_output=True)  # fmt: skip
        with _image(context) as (_tag, built):
            assert built.returncode != 0, extra
            assert "cat-file -e" in built.stdout + built.stderr, (
                extra
            )  # it was the leak guard that stopped it


def test_the_dependencies_are_in_the_image_and_work_with_no_network(tasks: dict[str, Path]) -> None:
    script = (
        "python3 -c 'import semver, pytest; print(semver.__version__, pytest.__version__)'; "
        "python3 -m pytest -q -p no:cacheprovider 2>&1 | tail -n 1; "
        "python3 -c 'import socket; socket.create_connection((\"pypi.org\", 443), timeout=5)' 2>/dev/null"
        " && echo network-reached || echo no-network"
    )
    with _image(tasks[ORDER] / "environment") as (tag, built):
        assert built.returncode == 0, built.stderr[-2000:]
        ran = _docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--user",
            "coder",
            "--workdir",
            "/app",
            tag,
            "sh",
            "-c",
            script,
        )
    lines = ran.stdout.strip().splitlines()
    assert lines[0] == "3.0.2 8.3.5"  # the versions requirements.txt pins
    assert lines[1].startswith("6 passed")  # the start commit's suite, as the agent's user, offline
    assert lines[2] == "no-network"


@pytest.fixture
def running_worker() -> Iterator[None]:
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=180)


def _state(experiment_id: object) -> str:
    with session_scope() as active:
        return active.scalar(select(Experiment.state).where(Experiment.id == experiment_id)) or ""


def test_both_pytest_tasks_tell_the_reference_and_fixture_agents_apart_through_harbor(
    session: Session, tasks: dict[str, Path], agents: dict[str, AgentConfig], running_worker: None
) -> None:
    """The image is built by Harbor with pip's network; every phase after it runs with none."""
    imported = [import_task(session, tasks[task_id], get_settings()) for task_id in (ORDER, CANDIDATE)]
    for task in imported:
        approve(session, task)  # the real checkers ran in the first test of this file
    dataset = create_dataset_version(session, "pytest-toolchain", imported)
    freeze_dataset(session, dataset)
    experiment = create_experiment(
        session, "pytest", dataset.id, [agents[name].id for name in PLAIN_AGENTS], 1
    )
    start_experiment(session, experiment.id)
    session.commit()
    deadline = time.monotonic() + 1500
    while _state(experiment.id) == "running":
        assert time.monotonic() < deadline, "the experiment did not finish"
        time.sleep(2)

    detail = TestClient(app).get(f"/experiments/{experiment.id}").json()
    assert detail["state"] == "complete"
    solved = {run["agent"]["name"]: (run["solved"], run["graded"]) for run in detail["runs"]}
    assert solved == {
        "oracle": (2, 2), "nop": (0, 2), "fixture-alt-fix": (2, 2), "fixture-wrong-fix": (0, 2),
        "fixture-regression": (0, 2),
    }  # fmt: skip
    for run in detail["runs"]:
        assert all(attempt["network_enforcement"] == "none-overlay" for attempt in run["attempts"])
    assert _docker("ps", "-aq", "--filter", "name=bumpkit--").stdout.split() == []
