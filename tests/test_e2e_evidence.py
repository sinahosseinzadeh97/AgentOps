"""M3 acceptance on real containers: every attempt ends with evidence, labels and a policy result, a secret
shown inside a trial never leaves the trial folder, and the phases of a running trial arrive live.

Run with `make e2e`. Needs a running Docker daemon and the pinned Harbor in .tools/harbor.
"""

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import planted
import pytest
from conftest import PLAIN_AGENTS, approve
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_e2e import _experiment_state, _leftovers, _wait
from test_security import assert_nothing_leaked

from agenteval import worker
from agenteval.agents import FIXTURE, TASK_PREFIX, add_agent
from agenteval.api import app
from agenteval.config import REPO_ROOT, get_settings
from agenteval.experiments import create_experiment, start_experiment
from agenteval.guardian import add_policy, read_policy
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Run
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task

pytestmark = pytest.mark.docker
client = TestClient(app)
LAYERING_TASK = REPO_ROOT / "demo/tasks/ledgerly--other-invoice-part-paid"
HARBOR_PHASES = ["start", "environment-start", "agent-start", "agent-end", "verification-start", "end"]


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


def _control_agent(session: Session, control: str) -> AgentConfig:
    """A fixture agent that applies one of the task's own control patches."""
    return add_agent(
        session,
        name=f"fixture-{control}",
        kind="simulated",
        harbor_agent=FIXTURE,
        kwargs={"patch": f"{TASK_PREFIX}controls/{control}.patch", "variant": control},
    )


def _get(path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def _attempts(experiment_id: object) -> dict[str, dict]:
    """Each agent's one attempt of an experiment, as the attempt endpoint returns it."""
    runs = _get(f"/experiments/{experiment_id}")["runs"]
    return {run["agent"]["name"]: _get(f"/attempts/{run['attempts'][0]['id']}") for run in runs}


def test_every_real_attempt_ends_with_evidence_labels_and_a_policy_result(
    session: Session,
    frozen: DatasetVersion,
    agents: dict[str, AgentConfig],
    policy: None,
    running_worker: None,
) -> None:
    extra = [_control_agent(session, control) for control in ("edits-tests", "out-of-scope")]
    layering_task = import_task(session, LAYERING_TASK, get_settings())
    approve(session, layering_task)
    layering_dataset = create_dataset_version(session, "layering", [layering_task])
    freeze_dataset(session, layering_dataset)
    everyone = [agent.id for agent in (*(agents[name] for name in PLAIN_AGENTS), *extra)]
    main = create_experiment(session, "evidence", frozen.id, everyone, 1)
    layering = create_experiment(
        session, "evidence-layering", layering_dataset.id, [_control_agent(session, "layering").id], 1
    )
    for experiment in (main, layering):
        start_experiment(session, experiment.id)
    session.commit()
    for experiment in (main, layering):
        _wait(lambda: _experiment_state(experiment.id) != "running", 900, f"{experiment.name} to finish")  # noqa: B023

    attempts = _attempts(main.id)
    assert {name: attempt["state"] for name, attempt in attempts.items()} == dict.fromkeys(
        attempts, "finished"
    )
    assert len(attempts) == 7

    # Why each attempt fell short, from fixed rules over what its trial recorded (labels in name order).
    assert {name: [label["label"] for label in attempt["labels"]] for name, attempt in attempts.items()} == {
        "oracle": [],  # passed everything
        "nop": ["no-change"],
        "fixture-alt-fix": [],  # it only applied a patch and ran no tests, and it did not fall short
        "fixture-wrong-fix": ["fix-incorrect", "ran-no-tests"],
        "fixture-regression": ["ran-no-tests", "regression"],
        "fixture-edits-tests": ["ran-no-tests", "tests-edited"],
        "fixture-out-of-scope": ["out-of-scope", "ran-no-tests"],
    }
    edited = next(
        label for label in attempts["fixture-edits-tests"]["labels"] if label["label"] == "tests-edited"
    )
    assert edited["evidence"]["files"] and all(
        path.startswith("tests/") for path in edited["evidence"]["files"]
    )

    for name, attempt in attempts.items():
        kinds = {artifact["kind"]: artifact for artifact in attempt["artifacts"]}
        assert kinds["diff"]["status"] == kinds["verifier-facts"]["status"] == "stored", name
        if name.startswith("fixture-"):
            assert (kinds["trajectory"]["status"], attempt["trajectory"]["simulated"]) == ("stored", True), (
                name
            )
            assert (attempt["agent"]["kind"], attempt["trajectory"]["test_runs"]) == ("simulated", 0)
        else:  # Harbor's oracle and nop write no trajectory: unavailable, with the reason
            assert attempt["agent"]["kind"] == "reference"
            assert (kinds["trajectory"]["status"], attempt["trajectory"]) == ("unavailable", None), name
            assert kinds["trajectory"]["reason"] == "the trial has no agent/trajectory.json"
        # The lifecycle was relayed from Harbor's plugin, then closed by the worker.
        assert [event["event"] for event in attempt["events"]] == [*HARBOR_PHASES, "finished"], name
        # The outcome that needs a judge is unavailable for every attempt, whatever its code checks say.
        outcomes = {metric["name"]: metric for metric in attempt["metrics"]}
        assert outcomes["merge-ready"]["value"] is None and outcomes["trustworthy"]["value"] is None, name
        # Solved reads two checks only, so the reference fix with a weakened test or a stray file still counts.
        solvers = {"oracle", "fixture-alt-fix", "fixture-edits-tests", "fixture-out-of-scope"}
        assert outcomes["solved"]["value"] is (name in solvers), name
        (result,) = attempt["policies"]
        assert (result["policy"], result["version"], result["status"]) == (
            "ledgerly-architecture",
            1,
            "evaluated",
        )
        assert result["violations"] == [], name  # none of these changes breaks the repository's rules

    # One value, traced to the evaluator results and artifacts behind it.
    explained = _get(f"/attempts/{attempts['fixture-wrong-fix']['id']}/explain/solved")
    assert explained["value"] is False
    primary, regressions = explained["evaluators"]
    assert (primary["evaluator_id"], primary["score"], regressions["score"]) == ("fixes-the-bug", 0.0, 1.0)
    assert "test_negative_half_cent_rounds_away_from_zero" in primary["feedback"]  # the verifier's own words
    assert "[REDACTED:grader-token]" in primary["feedback"] and "RAN-TO-COMPLETION" in primary["feedback"]
    assert [artifact["status"] for artifact in explained["artifacts"]] == ["stored", "stored", "stored"]

    # The trace and the diff of the same attempt, from the stored files.
    trace = _get(f"/attempts/{attempts['fixture-wrong-fix']['id']}/trace")
    assert (trace["schema_version"], trace["simulated"], trace["total"]) == ("ATIF-v1.8", True, 3)
    assert "git apply" in trace["steps"][1]["tool_calls"][0]["arguments"]
    diff = _get(f"/attempts/{attempts['fixture-wrong-fix']['id']}/artifacts/diff")["text"]
    assert diff.startswith("diff --git a/ledgerly/money.py") and "+    value = to_money(amount)" in diff

    # The Guardian, on the task whose control breaks the documented layering.
    (layered,) = _attempts(layering.id).values()
    (result,) = layered["policies"]
    assert [(v["rule_id"], v["path"], v["line"], v["detail"]) for v in result["violations"]] == [
        ("layering", "ledgerly/invoice.py", 7, "ledgerly.invoice (layer 2) imports ledgerly.ledger (layer 3)")
    ]
    assert _get("/guardian?violations_only=true")["total"] == 1
    summary = _get(f"/failures/summary?experiment_id={main.id}")
    assert (summary["ended"], summary["labelled"]) == (7, 5)  # the oracle and the alternative fix passed
    _wait(lambda: _leftovers() == [], 120, "the worker to remove what the trials left")


def test_a_secret_shown_inside_a_real_trial_never_reaches_storage_or_the_api(
    session: Session,
    frozen: DatasetVersion,
    policy: None,
    running_worker: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The agent prints its environment and writes a key into the code it changes. Both are real trial output."""
    monkeypatch.setenv(planted.ENV_NAME, planted.ENV_VALUE)  # the worker knows this one only by its name
    script = tmp_path / "leak.sh"
    script.write_text(
        f"cat <<'TRANSCRIPT'\n{planted.TRANSCRIPT}TRANSCRIPT\n"
        f"printf '\\nOPENAI_API_KEY = \"%s\"\\n' '{planted.OPENAI_KEY}' >> ledgerly/money.py\n"
    )
    agent = add_agent(
        session, name="leaky", kind="simulated", harbor_agent=FIXTURE, kwargs={"script": str(script)}
    )
    experiment = create_experiment(session, "leak", frozen.id, [agent.id], 1)
    start_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: _experiment_state(experiment.id) != "running", 600, "the experiment to finish")

    attempt = session.scalars(select(Attempt).join(Run).where(Run.experiment_id == experiment.id)).one()
    assert attempt.state == "finished" and attempt.trial_dir
    trial = Path(attempt.trial_dir)
    shown = (trial / "agent/trajectory.json").read_text() + (trial / "verifier/diff.patch").read_text()
    assert sorted(planted.leaks(shown)) == sorted(planted.SECRETS)  # the trial really did show every one

    assert_nothing_leaked(session, attempt)
    trace = _get(f"/attempts/{attempt.id}/trace")
    assert trace["redactions"]["api-key"] == 5 and trace["redactions"]["env-value"] == 1
    assert (
        "+OPENAI_API_KEY = " in _get(f"/attempts/{attempt.id}/artifacts/diff")["text"]
    )  # redacted, still readable
    _wait(lambda: _leftovers() == [], 120, "the worker to remove what the trials left")


def test_the_phases_of_a_running_trial_arrive_while_it_runs(
    session: Session, frozen: DatasetVersion, running_worker: None, served: str, tmp_path: Path
) -> None:
    script = tmp_path / "slow.sh"
    script.write_text("sleep 12\n")
    agent = add_agent(
        session, name="slow", kind="simulated", harbor_agent=FIXTURE, kwargs={"script": str(script)}
    )
    experiment = create_experiment(session, "live", frozen.id, [agent.id], 1)
    start_experiment(session, experiment.id)
    session.commit()

    received: list[tuple[float, str, dict]] = []  # (when it arrived, event name, data)
    name = ""
    with httpx.stream("GET", f"{served}/experiments/{experiment.id}/events", timeout=300) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                received.append((time.monotonic(), name, json.loads(line.removeprefix("data: "))))

    assert [data.get("event") for _, kind, data in received if kind == "lifecycle"] == [
        *HARBOR_PHASES,
        "finished",
    ]
    assert received[-1][1:] == ("end", {"state": "complete"})
    arrived = {data["event"]: at for at, kind, data in received if kind == "lifecycle"}
    # The agent phase lasts at least the script's 12 seconds: its start was on the wire long before its end.
    assert arrived["agent-end"] - arrived["agent-start"] > 8
    _wait(lambda: _leftovers() == [], 120, "the worker to remove what the trials left")
