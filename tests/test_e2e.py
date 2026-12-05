"""End to end with real containers: the whole pipeline, a killed worker, and a cancellation.

Run with `make e2e`. Needs a running Docker daemon and the pinned Harbor in .tools/harbor.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import DEMO_TASK, PLAIN_AGENTS
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval import worker
from agenteval.agents import FIXTURE, add_agent
from agenteval.api import app
from agenteval.config import get_settings
from agenteval.db import session_scope
from agenteval.experiments import cancel_experiment, create_experiment, start_experiment
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Job, Run

pytestmark = pytest.mark.docker
TASK_KEY = DEMO_TASK.name


def _docker(*args: str) -> list[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.split()


def _containers() -> list[str]:
    return _docker("ps", "-q", "--filter", f"name={TASK_KEY}")


def _leftovers() -> list[str]:
    images = _docker("images", "--format", "{{.Repository}}", "--filter", f"reference={TASK_KEY}__*")
    return _docker("ps", "-aq", "--filter", f"name={TASK_KEY}") + images


def _wait(condition: Callable[[], bool], seconds: int, what: str) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(1)


def _experiment_state(experiment_id: object) -> str:
    with session_scope() as session:
        return session.scalar(select(Experiment.state).where(Experiment.id == experiment_id)) or ""


def _attempt_states(experiment_id: object) -> list[str]:
    with session_scope() as session:
        return list(
            session.scalars(select(Attempt.state).join(Run).where(Run.experiment_id == experiment_id))
        )


@pytest.fixture
def running_worker() -> Iterator[None]:
    """A worker in this process, stopped at the end of the test."""
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=180)


@pytest.fixture
def slow_agent(session: Session, tmp_path: Path) -> AgentConfig:
    """A fixture agent that keeps its container busy long enough to be interrupted."""
    script = tmp_path / "slow.sh"
    script.write_text("sleep 25\n")
    agent = add_agent(
        session, name="slow", kind="simulated", harbor_agent=FIXTURE, kwargs={"script": str(script)}
    )
    session.commit()
    return agent


def test_reference_and_fixture_agents_through_the_whole_pipeline(
    session: Session, frozen: DatasetVersion, agents: dict[str, AgentConfig], running_worker: None
) -> None:
    experiment = create_experiment(
        session, "skeleton", frozen.id, [agents[name].id for name in PLAIN_AGENTS], 2
    )
    start_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: _experiment_state(experiment.id) != "running", 600, "the experiment to finish")

    detail = TestClient(app).get(f"/experiments/{experiment.id}").json()
    assert detail["state"] == "complete"
    solved = {run["agent"]["name"]: (run["solved"], run["graded"]) for run in detail["runs"]}
    assert solved == {
        "oracle": (2, 2),  # the reference fix
        "nop": (0, 2),  # nothing changed
        "fixture-alt-fix": (2, 2),  # a different correct design
        "fixture-wrong-fix": (0, 2),  # fixes positive amounts only
        "fixture-regression": (0, 2),  # the real fix, plus a break an existing test catches
    }
    for run in detail["runs"]:
        for attempt in run["attempts"]:
            assert attempt["network_enforcement"] == "none-overlay"
            assert attempt["try_no"] == 0
            assert attempt["cost_usd"] is None  # these agents report no usage: unavailable, not zero
    assert _leftovers() == []


def test_a_killed_worker_never_makes_a_trial_count_twice(
    session: Session, frozen: DatasetVersion, slow_agent: AgentConfig
) -> None:
    experiment = create_experiment(session, "crash", frozen.id, [slow_agent.id], 2)
    start_experiment(session, experiment.id)
    session.commit()

    first = subprocess.Popen([sys.executable, "-m", "agenteval.cli", "worker"], env=os.environ.copy())

    def both_running() -> bool:
        assert first.poll() is None, "the worker exited before it could be killed"
        return len(_containers()) == 2

    try:
        _wait(both_running, 300, "both trials to be running")
        first.send_signal(signal.SIGKILL)  # no chance to clean up
        first.wait(timeout=30)
    finally:
        if first.poll() is None:
            first.kill()
    assert _attempt_states(experiment.id) == [
        "running",
        "running",
    ]  # orphaned, exactly as a crash leaves them

    stop = threading.Event()
    second = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
    second.start()
    try:
        _wait(
            lambda: _experiment_state(experiment.id) != "running", 600, "the recovered experiment to finish"
        )
    finally:
        stop.set()
        second.join(timeout=180)

    session.expire_all()
    assert _experiment_state(experiment.id) == "complete"
    attempts = session.scalars(select(Attempt).join(Run).where(Run.experiment_id == experiment.id)).all()
    for attempt in attempts:
        jobs = session.scalars(select(Job).where(Job.attempt_id == attempt.id).order_by(Job.try_no)).all()
        assert [job.state for job in jobs] == ["failed", "succeeded"]
        assert "worker stopped" in (jobs[0].error or "")
        assert (attempt.state, attempt.try_no) == ("finished", 1)
        graded = [
            path
            for job in jobs
            for path in (get_settings().jobs_dir / worker.job_name(attempt.id, job.try_no)).glob(
                "*/verifier/reward.json"
            )
        ]
        assert len(graded) == 1, "exactly one try of each attempt may be graded"
    assert _leftovers() == []


def test_cancelling_a_running_experiment_stops_its_container(
    session: Session, frozen: DatasetVersion, slow_agent: AgentConfig, running_worker: None
) -> None:
    experiment = create_experiment(session, "cancel", frozen.id, [slow_agent.id], 1)
    start_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: len(_containers()) == 1, 300, "the trial to be running")

    cancel_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: _attempt_states(experiment.id) == ["cancelled"], 180, "the attempt to be cancelled")

    assert _experiment_state(experiment.id) == "cancelled"
    assert _containers() == []
    assert _leftovers() == []
