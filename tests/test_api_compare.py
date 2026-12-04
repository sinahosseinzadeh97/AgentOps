"""The compare endpoints and `aes compare`: the same report whichever way it is asked for, and the same refusals."""

import json
import uuid

import pytest
import trials
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agenteval import comparison, report, stats
from agenteval.agents import add_agent
from agenteval.api import app
from agenteval.cli import main as aes
from agenteval.experiments import create_experiment
from agenteval.models import AgentConfig, DatasetVersion, Experiment
from agenteval.tasks import create_dataset_version, freeze_dataset

client = TestClient(app)
Agents = dict[str, AgentConfig]


@pytest.fixture
def recorded(session: Session, bench: DatasetVersion, agents: Agents) -> Experiment:
    return trials.mixed_outcomes(session, bench, agents)


def run_of(experiment: Experiment, agent: str) -> uuid.UUID:
    return next(run.id for run in experiment.runs if run.agent_config.name == agent)


def _runs(experiment: Experiment, *agents: str) -> list[tuple[str, str]]:
    return [("run", str(run_of(experiment, agent))) for agent in agents]


def test_the_endpoint_returns_the_report_the_service_computes(session: Session, recorded: Experiment) -> None:
    asked = _runs(recorded, "oracle", "fixture-wrong-fix", "nop")
    response = client.get("/compare", params=asked)
    assert response.status_code == 200, response.text
    body = response.json()

    expected = comparison.compare(session, [uuid.UUID(run) for _, run in asked])
    assert body == report.to_json(expected)
    assert (body["metric"], body["seed"], body["family"]) == ("solved", stats.SEED, 3)
    assert [run["run"]["label"] for run in body["runs"]] == [
        "full/oracle",
        "full/fixture-wrong-fix",
        "full/nop",
    ]
    nop = body["runs"][2]
    assert (nop["met"], nop["decided"], nop["unavailable"], nop["rate"]["value"]) == (0, 2, 2, 0.0)
    assert nop["cost_usd"]["value"] is None and nop["cost_usd"]["reason"].startswith("unavailable")
    assert body["comparisons"][0]["difference"]["low"] is None  # no interval, and the reason instead
    assert "not enough data" in body["comparisons"][0]["difference"]["reason"]


def test_the_seed_and_the_metric_are_parameters_and_the_report_records_them(recorded: Experiment) -> None:
    asked = _runs(recorded, "oracle", "nop")
    seeded = client.get("/compare", params=[*asked, ("seed", "5"), ("metric", "merge-ready")]).json()
    assert (seeded["seed"], seeded["metric"], seeded["family"]) == (5, "merge-ready", 1)
    assert seeded["comparisons"][0]["test"]["p_value"] is None
    assert all(run["rate"]["value"] is None for run in seeded["runs"])


def test_a_refused_comparison_answers_with_the_rule_as_its_code(
    session: Session, bench: DatasetVersion, agents: Agents
) -> None:
    model = add_agent(
        session, name="model-a", kind="real", harbor_agent="codex", kwargs={}, model="m", needs_network=True
    )
    newer = create_dataset_version(session, "bench", [member.task_version for member in bench.members][:3])
    freeze_dataset(session, newer)
    base = create_experiment(session, "base", bench.id, [agents["oracle"].id, model.id], 1)
    other_version = create_experiment(session, "other-version", newer.id, [agents["nop"].id], 1)
    other_budget = create_experiment(session, "other-budget", bench.id, [agents["nop"].id], 2)
    session.commit()
    oracle = run_of(base, "oracle")

    refusals = {
        "different_dataset_version": [oracle, other_version.runs[0].id],
        "different_attempt_budget": [oracle, other_budget.runs[0].id],
        "simulated_against_real": [oracle, run_of(base, "model-a")],
        "same_run": [oracle, oracle],
    }
    for rule, runs in refusals.items():
        for path in ("/compare", "/compare/markdown"):
            response = client.get(path, params=[("run", str(run)) for run in runs])
            assert (response.status_code, response.json()["error"]["code"]) == (409, rule), response.text
            assert "base/oracle" in response.json()["error"]["message"]


def test_a_request_that_names_no_comparison_is_refused_in_the_usual_envelope(recorded: Experiment) -> None:
    oracle, nop = _runs(recorded, "oracle", "nop")
    one = client.get("/compare", params=[oracle])
    assert (one.status_code, one.json()["error"]["code"]) == (422, "invalid_request")
    unknown_metric = client.get("/compare", params=[oracle, nop, ("metric", "fastest")])
    assert (unknown_metric.status_code, unknown_metric.json()["error"]["code"]) == (422, "invalid_request")
    too_many = client.get("/compare", params=[oracle] * (comparison.MAX_RUNS + 1))
    assert too_many.status_code == 422
    missing = client.get("/compare", params=[oracle, ("run", str(uuid.uuid4()))])
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found")
    for seed in ("-1", str(2**32)):
        refused = client.get("/compare", params=[oracle, nop, ("seed", seed)])
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, "invalid_request")


def test_the_markdown_export_is_the_same_report_as_text(session: Session, recorded: Experiment) -> None:
    asked = _runs(recorded, "oracle", "fixture-wrong-fix")
    response = client.get("/compare/markdown", params=asked)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    expected = comparison.compare(session, [uuid.UUID(run) for _, run in asked])
    assert response.text == report.to_markdown(expected)
    assert str(expected.dataset.integrity_hash) in response.text


def test_runs_are_listed_with_what_decides_whether_they_may_be_compared(
    session: Session, bench: DatasetVersion, recorded: Experiment
) -> None:
    page = client.get("/runs").json()
    assert (page["total"], len(page["items"])) == (3, 3)
    by_label = {item["label"]: item for item in page["items"]}
    assert sorted(by_label) == ["full/fixture-wrong-fix", "full/nop", "full/oracle"]
    oracle = by_label["full/oracle"]
    assert oracle["run_id"] == str(run_of(recorded, "oracle"))
    assert (oracle["dataset_name"], oracle["dataset_version"], oracle["attempts_per_task"]) == ("bench", 1, 1)
    assert oracle["dataset_version_id"] == str(bench.id)
    assert (oracle["agent"]["kind"], oracle["experiment_state"]) == ("reference", recorded.state)
    assert client.get("/runs", params={"limit": 1, "offset": 2}).json()["items"][0]["label"] in by_label


def test_the_command_line_prints_the_report_the_endpoint_returns(
    recorded: Experiment, capsys: pytest.CaptureFixture[str]
) -> None:
    oracle, nop = run_of(recorded, "oracle"), run_of(recorded, "nop")
    over_http = client.get("/compare", params=[("run", str(oracle)), ("run", str(nop))]).json()

    assert aes(["compare", "full/oracle", str(nop), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == over_http

    assert aes(["compare", "full/oracle", "full/nop", "--seed", "5"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("# Comparison of 2 runs: solved") and "seed 5" in printed


def test_the_command_line_names_the_rule_that_refused_a_comparison(
    session: Session, bench: DatasetVersion, agents: Agents, capsys: pytest.CaptureFixture[str]
) -> None:
    create_experiment(session, "once", bench.id, [agents["oracle"].id], 1)
    create_experiment(session, "twice", bench.id, [agents["oracle"].id], 2)
    session.commit()

    assert aes(["compare", "once/oracle", "twice/oracle", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: different_attempt_budget: ")
    assert aes(["compare", "once/oracle", "nowhere/oracle"]) == 2
    assert capsys.readouterr().err.startswith("error: not_found: ")


def test_the_command_line_refuses_a_seed_the_endpoint_would_refuse(
    recorded: Experiment, capsys: pytest.CaptureFixture[str]
) -> None:
    for seed in ("-1", str(2**40)):
        assert aes(["compare", "full/oracle", "full/nop", "--seed", seed]) == 2
        captured = capsys.readouterr()
        assert captured.out == "" and captured.err.startswith("error: invalid_seed: ")
