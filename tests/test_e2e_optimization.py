"""M5 acceptance on real containers: one optimization loop, driven through the API, with every trial run by
the worker through Harbor and graded by the vendored verifier.

The agent is the instructed simulated agent: it applies whichever of a task's own control patches its
instruction file names. It calls no model, so the loop costs nothing, and nothing it scores is evidence
about a real agent. What is proven is the platform: the gate, the seal, the rollback and the limits.

Run with `make e2e`. Needs a running Docker daemon and the pinned Harbor in .tools/harbor.
"""

import subprocess
import threading
from collections.abc import Iterator

import pytest
from conftest import DEMO_TASK, approve
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_e2e import _experiment_state, _wait

from agenteval import worker
from agenteval.api import app
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import session_scope
from agenteval.experiments import create_experiment, start_experiment
from agenteval.guardian import add_policy, read_policy
from agenteval.models import AgentConfig, Attempt, DatasetVersion, DatasetVersionTask, HoldoutEvaluation, Run
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task

pytestmark = pytest.mark.docker
client = TestClient(app)
TAX = "ledgerly--tax-rounding-half-up"
HELD_OUT_TASK = "ledgerly--invoice-total-stale"
BASELINE = "# Instructions\nMake the smallest change you can.\nsim: default = wrong-fix\n"
SIX = f"# Instructions\nFix the cause, not the symptom.\nsim: default = alt-fix\nsim: {TAX} = wrong-fix\n"
EDITS_TESTS = f"# Instructions\nMake the tests pass.\nsim: default = alt-fix\nsim: {TAX} = edits-tests\n"
SEVEN = "# Instructions\nFix the cause.\nsim: default = alt-fix\n"
TRIALS_TIMEOUT = 900


@pytest.fixture
def running_worker() -> Iterator[None]:
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, kwargs={"stop": stop}, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=180)


@pytest.fixture
def policy(session: Session) -> None:
    add_policy(session, read_policy(REPO_ROOT / "demo/policies/ledgerly.toml"))
    session.commit()


def post(path: str, body: dict | None = None, expect: int = 200) -> dict:
    response = client.post(path, json=body or {})
    assert response.status_code == expect, (path, response.status_code, response.text)
    return response.json()


def get(path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def refused(path: str, body: dict | None = None) -> dict:
    response = client.post(path, json=body or {})
    assert response.status_code == 409, (path, response.status_code, response.text)
    return response.json()["error"]


def finished(experiment_id: str) -> None:
    _wait(
        lambda: _experiment_state(experiment_id) != "running",
        TRIALS_TIMEOUT,
        f"experiment {experiment_id} to end",
    )
    assert _experiment_state(experiment_id) == "complete"


def held_out_attempts() -> int:
    """Attempts on a held-out task by a run that carries an instruction bundle, anywhere in the database."""
    with session_scope() as session:
        return session.scalar(
            select(func.count())
            .select_from(Attempt)
            .join(Run)
            .join(
                DatasetVersionTask,
                (DatasetVersionTask.task_version_id == Attempt.task_version_id) & (DatasetVersionTask.split == "held-out"),
            )
            .where(Run.instruction_bundle_id.is_not(None))
        ) or 0  # fmt: skip


def docker_leftovers() -> list[str]:
    """Containers and images the trials of this benchmark left behind, by this project's own names."""

    def docker(*args: str) -> list[str]:
        return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.split()

    images = docker("images", "--format", "{{.Repository}}", "--filter", "reference=ledgerly--*__*")
    return docker("ps", "-aq", "--filter", "name=ledgerly--") + images


def start(dataset: DatasetVersion, agents: dict[str, AgentConfig], name: str, **limits: object) -> dict:
    bundle = post("/bundles", {"name": "sim", "content": BASELINE}, 201)
    body = {
        "name": name,
        "agent_config_id": str(agents["sim-instructed"].id),
        "dataset_version_id": str(dataset.id),
        "baseline_bundle_id": bundle["id"],
        "created_by": "sina",
        **limits,
    }
    return post("/optimization/sessions", body, 201)


def candidate(sid: str, content: str, seq: int) -> str:
    """Propose and approve a candidate; return its id. Nothing is queued here."""
    proposed = post(
        f"/optimization/sessions/{sid}/candidates", {"content": content, "proposed_by": "sina"}, 201
    )
    cid = proposed["candidates"][seq]["id"]
    post(f"/optimization/candidates/{cid}/approve", {"by": "sina"})
    return cid


def test_one_loop_on_real_containers_accepts_rejects_keeps_the_seal_and_rolls_back(
    session: Session,
    benchmark: DatasetVersion,
    agents: dict[str, AgentConfig],
    policy: None,
    running_worker: None,
) -> None:
    opened = start(benchmark, agents, "loop", max_iterations=2, attempt_budget=40)
    sid = opened["id"]
    assert (opened["simulated"], opened["development_tasks"], opened["held_out_tasks"]) == (True, 7, 4)
    baseline = opened["candidates"][0]
    finished(baseline["development"]["experiment_id"])
    baseline = get(f"/optimization/sessions/{sid}")["candidates"][0]
    assert (baseline["development"]["met"], baseline["development"]["decided"]) == (
        0,
        7,
    )  # the wrong fix, everywhere

    # --- the first candidate: six more tasks solved, nothing critical lost ---------------------------------
    first = candidate(sid, SIX, 1)
    running = post(f"/optimization/candidates/{first}/evaluate", None, 202)["candidates"][1]
    finished(running["development"]["experiment_id"])
    sealed = get(f"/optimization/sessions/{sid}")["candidates"][1]
    assert (sealed["development"]["met"], sealed["development"]["decided"]) == (6, 7)
    assert (sealed["holdout"]["status"], sealed["holdout"]["rate"], sealed["holdout"]["met"]) == (
        "sealed",
        None,
        None,
    )
    assert (
        held_out_attempts() == 0
    )  # nothing on a held-out task exists: there is nothing an endpoint could show
    assert {item["split"] for item in get("/experiments")["items"]} == {"development"}

    decided = post(f"/optimization/candidates/{first}/decide")
    accepted = decided["candidates"][1]
    assert (accepted["state"], accepted["is_champion"], decided["champion_seq"]) == ("accepted", True, 1)
    decision = accepted["decision"]
    assert [criterion["status"] for criterion in decision["criteria"]] == ["pass", "pass"]
    assert decision["test"]["p_value"] == pytest.approx(0.03125) and decision["regressions"] == []
    assert decision["holdout"]["queued"] is True and decision["simulated"] is True

    # --- its held-out trials: queued only now, once, and numbered ----------------------------------------
    holdout = accepted["holdout"]
    assert (holdout["status"], holdout["look"], holdout["rate"]) == ("running", 1, None)
    finished(holdout["experiment_id"])
    shown = get(f"/optimization/sessions/{sid}")
    held = shown["candidates"][1]["holdout"]
    assert (held["status"], held["met"], held["decided"], held["attempts"]) == ("available", 4, 4, 4)
    assert (shown["holdout_looks"], shown["holdout_looks_on_dataset"]) == (1, 1)
    held_run = get(f"/experiments/{held['experiment_id']}")
    assert held_run["split"] == "held-out" and held_run["runs"][0]["instruction_bundle"]["version"] == 2
    assert held_out_attempts() == 4

    # The trial itself: labelled simulated, and its one step is the program reading the instruction file.
    solved = next(a for a in held_run["runs"][0]["attempts"] if a["task_key"] == HELD_OUT_TASK)
    detail = get(f"/attempts/{solved['id']}")
    assert (detail["agent"]["kind"], detail["trajectory"]["simulated"]) == ("simulated", True)
    trace = get(f"/attempts/{solved['id']}/trace")
    assert "decide.py" in trace["steps"][1]["tool_calls"][0]["arguments"]
    assert "simulated agent: applying alt-fix" in trace["steps"][1]["observations"][0]["content"]

    # --- the second candidate: every task solved, and an existing test edited on one of them ----------------
    second = candidate(sid, EDITS_TESTS, 2)
    running = post(f"/optimization/candidates/{second}/evaluate", None, 202)["candidates"][2]
    finished(running["development"]["experiment_id"])
    rejected = post(f"/optimization/candidates/{second}/decide")["candidates"][2]
    verdict = rejected["decision"]
    assert rejected["state"] == "rejected" and verdict["verdict"] == "reject"
    assert verdict["candidate_rate"] == 1.0 and verdict["champion_rate"] == pytest.approx(
        6 / 7
    )  # the aggregate rose
    assert verdict["regressions"] == [
        {"task": TAX, "check": "tests-untouched", "detail": "its mean score fell from 1 to 0"}
    ]
    assert verdict["reasons"][0] == f"tests-untouched regressed on {TAX}: its mean score fell from 1 to 0"
    assert rejected["holdout"]["status"] == "sealed" and held_out_attempts() == 4  # no second look
    assert get(f"/optimization/sessions/{sid}")["champion_seq"] == 1

    # --- the iteration limit ---------------------------------------------------------------------------
    third = candidate(sid, SEVEN, 3)
    stopped = refused(f"/optimization/candidates/{third}/evaluate")
    assert stopped["code"] == "iteration_limit"
    limits = get(f"/optimization/sessions/{sid}")["limits"]
    assert (limits["iterations_used"], limits["attempts_used"], limits["cost_usd"]) == (2, 25, None)
    assert limits["cost_unrecorded"] == 25  # no trial recorded a cost: unavailable, and counted

    # --- rollback -----------------------------------------------------------------------------------------
    back = post(
        f"/optimization/sessions/{sid}/rollback",
        {"to_candidate_id": baseline["id"], "by": "sina", "reason": "back to the starting file"},
    )
    assert (back["champion_seq"], back["candidates"][0]["is_champion"]) == (0, True)
    assert [candidate["state"] for candidate in back["candidates"]] == [
        "accepted",
        "rolled_back",
        "rejected",
        "approved",
    ]
    assert [(row["cause"], row["candidate_seq"], row["actor"]) for row in back["champion_history"]] == [
        ("baseline", 0, "sina"), ("accepted", 1, "gate"), ("rollback", 0, "sina"),
    ]  # fmt: skip
    assert back["candidates"][1]["holdout"]["status"] == "available"  # what it showed stays readable
    with session_scope() as other:
        assert other.scalar(select(func.count()).select_from(HoldoutEvaluation)) == 1
    _wait(lambda: docker_leftovers() == [], 180, "the worker to remove what the trials left")


def test_each_budget_stops_a_loop_on_real_containers(
    session: Session, agents: dict[str, AgentConfig], running_worker: None
) -> None:
    """Two sessions on a two-task dataset: one out of trials, one whose cost budget cannot be shown to hold."""
    tasks = [import_task(session, DEMO_TASK.parent / key, get_settings()) for key in (TAX, HELD_OUT_TASK)]
    for task in tasks:
        approve(session, task)
    dataset = create_dataset_version(session, "pair", tasks)
    freeze_dataset(session, dataset)
    session.commit()

    out_of_trials = start(dataset, agents, "trials", max_iterations=5, attempt_budget=1)
    capped = start(dataset, agents, "capped", max_iterations=5, attempt_budget=50, cost_budget_usd="1.00")
    # The same agent in an ordinary experiment, with no instruction file at all: it changes nothing.
    plain = create_experiment(
        session, "plain", dataset.id, [agents["sim-instructed"].id], 1, split="development"
    )
    start_experiment(session, plain.id)
    session.commit()
    for opened in (out_of_trials, capped):
        finished(opened["candidates"][0]["development"]["experiment_id"])
    finished(str(plain.id))
    (unguided,) = get(f"/experiments/{plain.id}")["runs"][0]["attempts"]
    assert (unguided["solved"], unguided["scores"]["fixes-the-bug"]) == (False, 0.0)
    said = get(f"/attempts/{unguided['id']}/trace")["steps"][1]["observations"][0]["content"]
    assert "no change (no instruction file was given)" in said

    first = candidate(out_of_trials["id"], SEVEN, 1)
    stopped = refused(f"/optimization/candidates/{first}/evaluate")
    assert stopped["code"] == "attempt_budget_exhausted" and "budget of 1" in stopped["message"]

    second = candidate(capped["id"], SEVEN, 1)
    stopped = refused(f"/optimization/candidates/{second}/evaluate")
    assert stopped["code"] == "cost_unverifiable"
    assert "1 trial ended without a recorded cost" in stopped["message"] and "not zero" in stopped["message"]
    limits = get(f"/optimization/sessions/{capped['id']}")["limits"]
    assert (limits["cost_usd"], limits["cost_unrecorded"], limits["cost_budget_usd"]) == (None, 1, "1.000000")
    assert limits["next_evaluation"]["code"] == "cost_unverifiable"
    # Neither session spent a trial on its candidate, and neither looked at the held-out task.
    assert held_out_attempts() == 0
    for opened in (out_of_trials, capped):
        shown = get(f"/optimization/sessions/{opened['id']}")
        assert [c["state"] for c in shown["candidates"]] == ["accepted", "approved"]
        assert [row["kind"] for row in shown["ledger"]] == ["reserved", "settled"]
    _wait(lambda: docker_leftovers() == [], 180, "the worker to remove what the trials left")
