"""The optimization endpoints and `aes bundle` / `aes optimize`: one loop driven each way, the same service
behind both, the same refusals. Trials are recorded without a container (trials.run_queued).
"""

import json
import uuid
from pathlib import Path

import pytest
import trials
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval import bundles, comparison, optimization, stats
from agenteval.api import app
from agenteval.cli import main as aes
from agenteval.experiments import ExperimentError, create_experiment
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Run

client = TestClient(app)
Agents = dict[str, AgentConfig]
TAX = "ledgerly--tax-rounding-half-up"
BASELINE = "sim: default = wrong-fix\n"
SIX = f"sim: default = alt-fix\nsim: {TAX} = wrong-fix\n"
EDITS_TESTS = f"sim: default = alt-fix\nsim: {TAX} = edits-tests\n"
HELD_OUT = {
    "ledgerly--invoice-total-stale",
    "ledgerly--release-red-build",
    "ledgerly--split-loses-a-cent",
    "ledgerly--transfer-of-nothing",
}


def post(path: str, body: dict | None = None, expect: int = 200) -> dict:
    response = client.post(path, json=body or {})
    assert response.status_code == expect, (path, response.status_code, response.text)
    return response.json()


def get(path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def refused(path: str, body: dict | None, status: int) -> str:
    response = client.post(path, json=body or {})
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()["error"]["code"]


def opened(benchmark: DatasetVersion, agents: Agents, **overrides: object) -> dict:
    bundle = post("/bundles", {"name": "sim", "content": BASELINE}, 201)
    body = {
        "name": "loop",
        "agent_config_id": str(agents["sim-instructed"].id),
        "dataset_version_id": str(benchmark.id),
        "baseline_bundle_id": bundle["id"],
        "max_iterations": 2,
        "attempt_budget": 60,
        "created_by": "sina",
        **overrides,
    }
    return post("/optimization/sessions", body, 201)


def run_trials(session: Session) -> None:
    session.rollback()  # a fresh look at what the request just committed
    trials.run_queued(session)


# --- bundles -------------------------------------------------------------------------------------------


def test_a_bundle_goes_in_and_comes_back_as_the_same_text() -> None:
    hostile = BASELINE + "<script>alert(1)</script> {{7*7}} $(id)\n"
    created = post("/bundles", {"name": "sim", "content": hostile}, 201)

    assert (created["name"], created["version"], created["content"]) == ("sim", 1, hostile)
    assert created["size_bytes"] == len(hostile.encode()) and len(created["sha256"]) == 64
    assert post("/bundles", {"name": "sim", "content": hostile}, 201)["id"] == created["id"]  # same content
    assert post("/bundles", {"name": "sim", "content": BASELINE}, 201)["version"] == 2
    assert get(f"/bundles/{created['id']}")["content"] == hostile
    listed = get("/bundles")
    assert [(item["name"], item["version"]) for item in listed["items"]] == [("sim", 2), ("sim", 1)]
    assert "content" not in listed["items"][0]  # a list carries no file text
    assert client.get(f"/bundles/{uuid.uuid4()}").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"name": "sim", "content": "x" * 70_000},
        {"name": "sim", "content": "é" * 40_000},  # under the character limit, over the byte limit
        {"name": "sim", "content": ""},
        {"name": "sim", "content": "nul \x00 inside"},
        {"name": "../sim", "content": "ok"},
        {"name": "sim"},
    ],
)
def test_a_file_that_is_too_large_or_cannot_be_stored_is_a_422(body: dict) -> None:
    response = client.post("/bundles", json=body)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] in ("bundle_refused", "invalid_request")
    assert get("/bundles")["total"] == 0


# --- one loop over HTTP -----------------------------------------------------------------------------------


def test_the_loop_runs_over_http_and_every_step_answers_with_the_session(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    started = opened(benchmark, agents)
    assert (started["simulated"], started["agent_kind"], started["champion_seq"]) == (True, "simulated", 0)
    assert "no evidence about any real agent" in started["caveat"]
    assert (started["development_tasks"], started["held_out_tasks"]) == (7, 4)
    assert started["limits"]["next_evaluation"] == {
        "allowed": False, "code": "session_busy", "reason": "trials this session queued earlier have not ended yet",
    }  # fmt: skip
    sid = started["id"]
    run_trials(session)

    proposed = post(
        f"/optimization/sessions/{sid}/candidates", {"content": SIX, "proposed_by": "sina", "note": "n"}, 201
    )
    first = proposed["candidates"][1]
    assert (first["seq"], first["state"], first["source"], first["holdout"]["status"]) == (
        1,
        "proposed",
        "human",
        "sealed",
    )
    cid = first["id"]
    assert refused(f"/optimization/candidates/{cid}/evaluate", None, 409) == "not_approved"
    assert (
        post(f"/optimization/candidates/{cid}/approve", {"by": "sina"})["candidates"][1]["state"]
        == "approved"
    )
    assert refused(f"/optimization/candidates/{cid}/approve", {"by": "sina"}, 409) == "invalid_state"
    assert (
        post(f"/optimization/candidates/{cid}/evaluate", None, 202)["candidates"][1]["state"] == "evaluating"
    )
    assert refused(f"/optimization/candidates/{cid}/decide", None, 409) == "not_finished"
    run_trials(session)

    decided = post(f"/optimization/candidates/{cid}/decide")
    accepted = decided["candidates"][1]
    assert (accepted["state"], accepted["is_champion"], decided["champion_seq"]) == ("accepted", True, 1)
    decision = accepted["decision"]
    assert (decision["verdict"], decision["test"]["name"]) == ("accept", "sign-flip")
    assert decision["seed"] == stats.SEED
    assert decision["test"]["p_value"] == pytest.approx(0.03125) and decision["holdout"]["queued"] is True
    assert [c["status"] for c in decision["criteria"]] == ["pass", "pass"]
    assert accepted["holdout"]["status"] == "running" and accepted["holdout"]["rate"] is None
    run_trials(session)
    held = get(f"/optimization/sessions/{sid}")["candidates"][1]["holdout"]
    assert (held["status"], held["look"], held["met"], held["decided"]) == ("available", 1, 4, 4)
    assert held["rate"]["value"] == 1.0 and held["rate"]["method"] == "Wilson score interval"

    second = post(
        f"/optimization/sessions/{sid}/candidates", {"content": EDITS_TESTS, "proposed_by": "sina"}, 201
    )
    cid2 = second["candidates"][2]["id"]
    post(f"/optimization/candidates/{cid2}/approve", {"by": "sina"})
    post(f"/optimization/candidates/{cid2}/evaluate", None, 202)
    run_trials(session)
    rejected = post(f"/optimization/candidates/{cid2}/decide")["candidates"][2]
    assert (rejected["state"], rejected["holdout"]["status"]) == ("rejected", "sealed")
    assert rejected["decision"]["regressions"] == [
        {"task": TAX, "check": "tests-untouched", "detail": "its mean score fell from 1 to 0"}
    ]

    third = post(
        f"/optimization/sessions/{sid}/candidates",
        {"content": "sim: default = alt-fix\n", "proposed_by": "sina"},
        201,
    )
    cid3 = third["candidates"][3]["id"]
    post(f"/optimization/candidates/{cid3}/approve", {"by": "sina"})
    assert refused(f"/optimization/candidates/{cid3}/evaluate", None, 409) == "iteration_limit"
    turned_down = post(
        f"/optimization/candidates/{cid3}/reject", {"by": "sina", "reason": "out of iterations"}
    )
    assert turned_down["candidates"][3]["decision"]["by"] == "sina"

    baseline = decided["candidates"][0]["id"]
    assert (
        refused(
            f"/optimization/sessions/{sid}/rollback",
            {"to_candidate_id": cid, "by": "sina", "reason": "r"},
            409,
        )
        == "already_champion"
    )
    back = post(
        f"/optimization/sessions/{sid}/rollback",
        {"to_candidate_id": baseline, "by": "sina", "reason": "held-out was a surprise"},
    )
    assert (back["champion_seq"], back["candidates"][1]["state"]) == (0, "rolled_back")
    assert [(row["cause"], row["candidate_seq"]) for row in back["champion_history"]] == [
        ("baseline", 0), ("accepted", 1), ("rollback", 0),
    ]  # fmt: skip
    assert [(row["kind"], row["purpose"], row["attempts"]) for row in back["ledger"]] == [
        ("reserved", "baseline", 7), ("settled", "baseline", 7), ("reserved", "development", 7),
        ("settled", "development", 7), ("reserved", "held-out", 4), ("settled", "held-out", 4),
        ("reserved", "development", 7), ("settled", "development", 7),
    ]  # fmt: skip
    assert all(row["cost_usd"] is None for row in back["ledger"])  # never 0 for a cost nobody recorded
    assert (back["limits"]["cost_usd"], back["limits"]["cost_unrecorded"]) == (None, 25)

    listed = get("/optimization/sessions")
    assert [(item["name"], item["champion_seq"], item["candidates"]) for item in listed["items"]] == [
        ("loop", 0, 4)
    ]
    assert listed["items"][0]["simulated"] is True


def test_held_out_results_are_not_readable_through_any_endpoint_before_acceptance(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    started = opened(benchmark, agents)
    run_trials(session)
    proposed = post(
        f"/optimization/sessions/{started['id']}/candidates", {"content": SIX, "proposed_by": "sina"}, 201
    )
    cid = proposed["candidates"][1]["id"]
    post(f"/optimization/candidates/{cid}/approve", {"by": "sina"})
    post(f"/optimization/candidates/{cid}/evaluate", None, 202)
    run_trials(session)

    # Everything any endpoint can show about this session's experiments, before the gate has spoken.
    experiments = get("/experiments")["items"]
    assert {(item["name"], item["split"]) for item in experiments} == {
        ("opt.loop.c0.dev", "development"), ("opt.loop.c1.dev", "development"),
    }  # fmt: skip
    seen = set()
    for item in experiments:
        detail = get(f"/experiments/{item['id']}")
        (run,) = detail["runs"]
        assert run["instruction_bundle"]["name"] == "sim"  # a run names the bundle it was given
        seen |= {attempt["task_key"] for attempt in run["attempts"]}
    assert seen and not seen & HELD_OUT
    assert all(row["split"] == "development" for row in get("/runs")["items"])
    candidate = get(f"/optimization/sessions/{started['id']}")["candidates"][1]
    assert (candidate["holdout"]["status"], candidate["holdout"]["rate"], candidate["holdout"]["met"]) == (
        "sealed",
        None,
        None,
    )
    assert session.scalar(select(Attempt.id).join(Run).where(Run.instruction_bundle_id.is_not(None)).limit(1))
    # The experiments endpoint cannot be used to run the bundle on them either: it takes no bundle at all.
    sneaky = {
        "name": "peek", "dataset_version_id": str(benchmark.id),
        "agent_config_ids": [str(agents["sim-instructed"].id)],
        "split": "held-out", "bundle_id": candidate["bundle"]["id"],
    }  # fmt: skip
    created = post("/experiments", sneaky, 201)
    assert created["split"] is None and created["runs"][0]["instruction_bundle"] is None


def test_refusals_carry_the_code_of_the_rule(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    started = opened(benchmark, agents, attempt_budget=7)
    sid = started["id"]
    again = {
        "name": "loop", "agent_config_id": str(agents["sim-instructed"].id), "dataset_version_id": str(benchmark.id),
        "baseline_bundle_id": get("/bundles")["items"][0]["id"], "max_iterations": 2, "attempt_budget": 60,
        "created_by": "sina",
    }  # fmt: skip
    assert refused("/optimization/sessions", again, 409) == "name_taken"
    assert (
        refused("/optimization/sessions", {**again, "name": "other", "attempt_budget": 3}, 409)
        == "attempt_budget_exhausted"
    )
    assert (
        refused("/optimization/sessions", {**again, "name": "other", "max_iterations": 0}, 422)
        == "invalid_request"
    )
    assert refused("/optimization/sessions", {**again, "name": "Bad Name"}, 422) == "invalid_request"
    assert (
        refused(
            "/optimization/sessions",
            {**again, "name": "other", "agent_config_id": str(agents["oracle"].id)},
            409,
        )
        == "agent_takes_no_instructions"
    )
    assert (
        refused(
            "/optimization/sessions", {**again, "name": "other", "baseline_bundle_id": str(uuid.uuid4())}, 404
        )
        == "not_found"
    )

    candidates = f"/optimization/sessions/{sid}/candidates"
    assert refused(candidates, {"content": BASELINE, "proposed_by": "sina"}, 409) == "same_as_champion"
    assert (
        refused(candidates, {"content": SIX, "proposed_by": "sina", "proposer": "model"}, 409)
        == "proposer_unavailable"
    )
    assert refused(candidates, {"content": "x" * 70_000, "proposed_by": "sina"}, 422) == "invalid_request"
    assert refused(candidates, {"content": "é" * 40_000, "proposed_by": "sina"}, 422) == "bundle_refused"
    assert refused(candidates, {"content": SIX, "proposed_by": ""}, 422) == "invalid_request"
    assert (
        refused(
            f"/optimization/sessions/{uuid.uuid4()}/candidates", {"content": SIX, "proposed_by": "sina"}, 404
        )
        == "not_found"
    )
    run_trials(session)
    cid = post(candidates, {"content": SIX, "proposed_by": "sina"}, 201)["candidates"][1]["id"]
    post(f"/optimization/candidates/{cid}/approve", {"by": "sina"})
    assert refused(f"/optimization/candidates/{cid}/evaluate", None, 409) == "attempt_budget_exhausted"
    assert refused(f"/optimization/candidates/{uuid.uuid4()}/decide", None, 404) == "not_found"
    # The gate takes no seed from the caller: one that could be chosen could be chosen to pass.
    assert refused(f"/optimization/candidates/{cid}/decide", {"seed": 7}, 409) == "invalid_state"
    reserved = {
        "name": "opt.loop.c1.dev",
        "dataset_version_id": str(benchmark.id),
        "agent_config_ids": [str(agents["oracle"].id)],
    }
    assert refused("/experiments", reserved, 409) == "name_reserved"
    assert client.get(f"/optimization/sessions/{uuid.uuid4()}").status_code == 404

    proposers = get("/optimization/proposers")
    assert [(p["name"], p["verification"], p["available"]) for p in proposers] == [
        ("human", "verified", True), ("model", "unverified", False),
    ]  # fmt: skip


def test_runs_on_different_splits_are_not_compared(
    session: Session, benchmark: DatasetVersion, agents: Agents
) -> None:
    agent = [agents["sim-instructed"].id]
    development = create_experiment(session, "dev", benchmark.id, agent, 1, split="development")
    held_out = create_experiment(session, "held", benchmark.id, agent, 1, split="held-out")
    session.commit()

    with pytest.raises(ExperimentError) as error:
        comparison.compare(session, [development.runs[0].id, held_out.runs[0].id])
    assert error.value.code == "different_split" and "development" in error.value.message


# --- the command line ---------------------------------------------------------------------------------------


def test_the_same_loop_from_the_command_line(
    session: Session,
    benchmark: DatasetVersion,
    agents: Agents,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {"baseline": BASELINE, "six": SIX, "edits": EDITS_TESTS}
    paths = {name: tmp_path / f"{name}.md" for name in files}
    for name, content in files.items():
        paths[name].write_text(content)

    def run(*arguments: str, code: int = 0) -> str:
        assert aes(list(arguments)) == code, capsys.readouterr()
        captured = capsys.readouterr()
        return captured.err if code else captured.out

    assert "sim v1" in run("bundle", "add", str(paths["baseline"]), "--name", "sim")
    assert "sim\tv1" in run("bundle", "list")
    started = run(
        "optimize", "start", "cli", "--agent", "sim-instructed", "--dataset", "benchmark", "--bundle", "sim",
        "--max-iterations", "2", "--attempt-budget", "60", "--by", "sina",
    )  # fmt: skip
    assert "session cli" in started and "SIMULATED" in started and "champion: candidate 0" in started
    run_trials(session)

    assert "candidate 1: proposed" in run("optimize", "propose", "cli", str(paths["six"]), "--by", "sina")
    assert run("optimize", "evaluate", "cli", "1", code=2).startswith("error: not_approved: ")
    run("optimize", "approve", "cli", "1", "--by", "sina")
    assert "candidate 1: evaluating" in run("optimize", "evaluate", "cli", "1")
    run_trials(session)
    decided = run("optimize", "decide", "cli", "1")
    assert "candidate 1: accepted" in decided and "champion: candidate 1" in decided
    run_trials(session)

    run("optimize", "propose", "cli", str(paths["edits"]), "--by", "sina", "--note", "edit the test")
    run("optimize", "approve", "cli", "2", "--by", "sina")
    run("optimize", "evaluate", "cli", "2")
    run_trials(session)
    rejected = run("optimize", "decide", "cli", "2")
    assert "candidate 2: rejected" in rejected
    assert f"tests-untouched regressed on {TAX}" in rejected

    shown = json.loads(run("optimize", "show", "cli", "--json"))
    over_http = get(f"/optimization/sessions/{shown['id']}")
    assert shown == over_http  # one view, whichever way it is asked for
    assert shown["candidates"][1]["holdout"]["status"] == "available"
    text = run("optimize", "show", "cli")
    assert "held-out: 4 of 4" in text and "look 1" in text and "iterations 2 of 2" in text
    assert "cost: unavailable" in text and "$0" not in text

    back = run("optimize", "rollback", "cli", "0", "--by", "sina", "--reason", "back to the start")
    assert "champion: candidate 0" in back and "candidate 1: rolled_back" in back
    assert run("optimize", "rollback", "cli", "0", "--by", "sina", "--reason", "x", code=2).startswith(
        "error: already_champion"
    )
    assert run("optimize", "show", "nowhere", code=2).startswith("error: not_found")
    assert run("bundle", "add", str(tmp_path / "missing.md"), "--name", "sim", code=2).startswith(
        "error: bundle_refused"
    )
    not_a_number = run(
        "optimize", "start", "nan", "--agent", "sim-instructed", "--dataset", "benchmark", "--bundle", "sim",
        "--max-iterations", "2", "--attempt-budget", "60", "--by", "sina", "--cost-budget", "NaN", code=2,
    )  # fmt: skip
    assert not_a_number.startswith("error: invalid_limit")
    assert optimization.find_session(session, "cli").name == "cli" and bundles.MAX_BYTES == 65536
