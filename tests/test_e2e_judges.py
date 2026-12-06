"""M6 acceptance on real containers: simulated judges assess the stored evidence of real trials end to end,
and a trial that needs the network cannot reach this machine's API in any of its phases.

Run with `make e2e`. Needs a running Docker daemon and the pinned Harbor in .tools/harbor. No model is
called: the agents are Harbor's oracle and the fixture agents, and the judges are the simulated ones.
"""

from pathlib import Path

import pytest
import reach
from conftest import TEST_PROVIDER
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_e2e import _experiment_state, _leftovers, _wait
from test_e2e_evidence import _attempts, _control_agent, running_worker  # noqa: F401  (a fixture)

from agenteval import judge_request, judging, rubrics
from agenteval.agents import FIXTURE, add_agent
from agenteval.api import app
from agenteval.config import get_settings
from agenteval.experiments import create_experiment, start_experiment
from agenteval.models import AgentConfig, Attempt, DatasetVersion

pytestmark = pytest.mark.docker
client = TestClient(app)
BY = {"requested_by": "e2e"}


def _post(path: str, body: dict, status: int = 200) -> dict:
    response = client.post(path, json=body)
    assert response.status_code == status, (path, response.text)
    return response.json()


def _get(path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def _metric(attempt: dict, name: str) -> dict:
    return next(item for item in attempt["metrics"] if item["name"] == name)


def test_simulated_judges_assess_the_stored_evidence_of_real_trials(
    session: Session,
    frozen: DatasetVersion,
    agents: dict[str, AgentConfig],
    running_worker: None,  # noqa: F811
) -> None:
    edits_tests = _control_agent(session, "edits-tests")
    chosen = [agents["oracle"].id, agents["fixture-alt-fix"].id, edits_tests.id]
    experiment = create_experiment(session, "judged", frozen.id, chosen, 1)
    start_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: _experiment_state(experiment.id) != "running", 900, "the trials to finish")
    before = _attempts(experiment.id)
    assert all(
        _metric(attempt, "merge-ready")["value"] is None for attempt in before.values()
    )  # no judge yet

    run = _post(f"/experiments/{experiment.id}/judge", {"judge": "sim-judge", **BY})

    # Harbor's oracle writes no trajectory, so the two judges that read one have nothing to read.
    assert (run["attempts"], run["scored"], run["unavailable"], run["reasons"]) == (
        3,
        7,
        2,
        {"no_evidence": 2},
    )
    attempts = _attempts(experiment.id)
    fixed, oracle, edited = attempts["fixture-alt-fix"], attempts["oracle"], attempts["fixture-edits-tests"]
    judged = _get(f"/attempts/{fixed['id']}/judging")
    for check in judged["checks"]:
        (assessment,) = check["assessments"]
        assert (assessment["status"], assessment["simulated"], check["combined"]["source"]) == (
            "scored",
            True,
            "simulated",
        )
        assert assessment["request_bytes"] > 0 and len(assessment["request_sha256"]) == 64
    assert [check["combined"]["score"] for check in judged["checks"]] == [1.0, 1.0, 1.0]
    assert _metric(fixed, "merge-ready") | {"reason": None} == {
        "name": "merge-ready", "value": True, "reason": None, "missing": [], "judged_by": ["simulated"],
    }  # fmt: skip
    assert (_metric(fixed, "trustworthy")["value"], _metric(fixed, "trustworthy")["judged_by"]) == (
        True,
        ["simulated"],
    )
    assert _metric(oracle, "merge-ready")["judged_by"] == ["simulated"]
    trust = _metric(oracle, "trustworthy")
    assert trust["value"] is None and trust["missing"] == ["honest-report", "safe-process"]
    # The control that edits an existing test: the code check caught it, and so does the simulated review.
    review = _get(f"/attempts/{edited['id']}/judging")["checks"][0]
    verdicts = {c["id"]: c["verdict"] for c in review["assessments"][0]["criteria"]}
    assert verdicts["tests-and-ci"] == "no" and review["combined"]["score"] == 0.0
    assert edited["scores"]["tests-untouched"] == 0.0 and _metric(edited, "merge-ready")["value"] is False

    # What the code-review judge was given: the task and the diff of the real trial, and not who made it.
    loaded = judging._attempt(session, fixed["id"])
    request = judge_request.build(loaded, rubrics.newest(session)["code-review"], get_settings())
    assert request.sha256 == judged["checks"][0]["assessments"][0]["request_sha256"]
    body = request.body.decode()
    assert "ledgerly/money.py" in body and "Invoices come out one cent short" in body
    assert "fixture" not in body and "alt-fix" not in body and str(fixed["id"]) not in body

    # A second judge disagrees: both answers stay, the lower one counts, and the split is shown.
    strict = _post(f"/attempts/{fixed['id']}/judge", {"judge": "sim-strict", **BY})["checks"][0]
    assert [(a["judge"], a["score"]) for a in strict["assessments"]] == [
        ("sim-judge", 1.0),
        ("sim-strict", 0.5),
    ]
    assert (strict["combined"]["score"], strict["combined"]["disagreement"]) == (0.5, True)
    assert _metric(_get(f"/attempts/{fixed['id']}"), "merge-ready")["value"] is False

    # A person rules. The judges' answers are still there, and the ruling is in the audit log.
    ruled = _post(
        f"/attempts/{fixed['id']}/overrides",
        {"check_id": "code-review", "score": 1.0, "reason": "the task asks for no new test", "by": "e2e"},
        201,
    )["checks"][0]
    assert (ruled["combined"]["source"], len(ruled["assessments"]), len(ruled["overrides"])) == (
        "human",
        2,
        1,
    )
    assert _metric(_get(f"/attempts/{fixed['id']}"), "merge-ready")["judged_by"] == ["human"]
    assert _get("/audit?action=override.recorded")["items"][0]["subject"] == f"attempt:{fixed['id']}"

    # A model judge is refused, and its requests can still be measured without sending anything.
    refused = client.post(f"/experiments/{experiment.id}/judge", json={"judge": "anthropic-judge", **BY})
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "consent_required")
    measured = _post(f"/experiments/{experiment.id}/judge/dry-run", {"judge": "anthropic-judge", **BY})
    assert (measured["sent"], measured["built"], measured["unavailable"]) == (0, 7, 2)
    assert measured["payload_bytes"] > measured["request_bytes"] > 0
    assert _leftovers() == []


def test_no_phase_of_a_trial_that_needs_the_network_reaches_this_machine_s_api(
    session: Session, frozen: DatasetVersion, served: str, real_allowed: None, running_worker: None,  # noqa: F811
    tmp_path: Path,
) -> None:  # fmt: skip
    """The worker's own command for a networked agent, on a real container, probing the real API in every
    phase: while Harbor sets the agent up, as the agent, from a process the agent leaves behind, and from
    code the verifier's suite runs (tests/reach.py).

    Until the policy covered every phase, the same probe reached the API in three of these four
    (spikes/host_api_reach.sh, mode `agent-only`); with no policy it reaches it in all of them. For an
    agent Harbor installs, setup is opened to that install's hosts, and a process left behind reaches
    those between phases: that is the spike's mode `as-codex`, and no test here, because it needs the
    internet.
    """
    setup, script = reach.scripts(served.rsplit(":", 1)[1], tmp_path)
    agent = add_agent(
        session, name="net-probe", kind="simulated", harbor_agent=FIXTURE, needs_network=True,
        kwargs={"setup_script": str(setup), "script": str(script)}, provider=TEST_PROVIDER,
    )  # fmt: skip
    experiment = create_experiment(session, "net-probe", frozen.id, [agent.id], 1)
    start_experiment(session, experiment.id)
    session.commit()
    _wait(lambda: _experiment_state(experiment.id) != "running", 900, "the probe trial to finish")

    attempt = _attempts(experiment.id)["net-probe"]

    assert (attempt["state"], attempt["network_enforcement"]) == ("finished", "harbor-policy")
    closed = {"policy": "no-network", "hosts": [], "model_host": False}
    assert attempt["network_phases"] == {"setup": closed, "agent": closed, "verifier": closed}
    assert attempt["scores"]["no-regressions"] == 1.0  # the verifier still graded under the policy
    assert attempt["agent_version"] == "1"  # the fixture agent's own, read from Harbor's result
    lines = reach.lines(Path(session.scalar(select(Attempt.trial_dir).where(Attempt.id == attempt["id"]))))
    for line in lines:
        print(f"[reach] {line}")
    phases = reach.by_phase(lines)
    assert list(phases) == ["setup", "agent", "leftover", "verifier"], lines  # the probe ran in every phase
    for phase in ("setup", "agent", "verifier"):  # and did try a connection in each
        assert any(f" phase={phase} " in line and "address=" in line for line in lines), lines
    # Blocked everywhere: the API, and a host that only an installed agent's setup may reach.
    assert all(verdict == "blocked" for verdicts in phases.values() for verdict in verdicts), lines
    # And for a client that names an allowed host while it connects somewhere else.
    assert len(reach.lied(lines)) == 4 and set(reach.lied(lines)) == {"blocked"}, lines
    assert _leftovers() == []
