"""The HTTP API: pagination, the error envelope, the experiment lifecycle, and how unavailable values are shown."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agenteval.api import app
from agenteval.experiments import create_experiment, start_experiment
from agenteval.harbor import TrialOutcome
from agenteval.models import AgentConfig, Attempt, DatasetVersion
from agenteval.queue import claim
from agenteval.states import transition
from agenteval.worker import record

client = TestClient(app)
Agents = dict[str, AgentConfig]


def _body(frozen: DatasetVersion, agents: Agents, **changes: object) -> dict[str, object]:
    body = {
        "name": "api-run",
        "dataset_version_id": str(frozen.id),
        "agent_config_ids": [str(agents["oracle"].id), str(agents["nop"].id)],
        "attempts_per_task": 2,
    }
    return {**body, **changes}


def test_health_and_readiness_report_what_they_checked() -> None:
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/ready")
    body = ready.json()
    assert body["checks"]["database"] is True
    assert ready.status_code == (200 if body["ready"] else 503)


def test_lists_are_paginated_and_bounded(agents: Agents) -> None:
    page = client.get("/agents", params={"limit": 2, "offset": 1}).json()
    assert (len(page["items"]), page["total"], page["limit"], page["offset"]) == (2, 4, 2, 1)
    assert client.get("/agents", params={"limit": 0}).status_code == 422
    assert client.get("/agents", params={"limit": 201}).status_code == 422


def test_an_experiment_is_created_as_a_draft_with_nothing_graded(
    frozen: DatasetVersion, agents: Agents
) -> None:
    created = client.post("/experiments", json=_body(frozen, agents))
    assert created.status_code == 201
    experiment = created.json()
    assert experiment["state"] == "draft"
    assert [run["agent"]["name"] for run in experiment["runs"]] == ["nop", "oracle"]
    for run in experiment["runs"]:
        assert (run["graded"], run["solved"], run["solved_rate"]) == (0, 0, None)
        assert len(run["attempts"]) == 2
        for attempt in run["attempts"]:
            assert attempt["solved"] is None
            assert set(attempt["scores"].values()) == {None}


def test_start_runs_once_and_cancel_ends_it(frozen: DatasetVersion, agents: Agents) -> None:
    experiment_id = client.post("/experiments", json=_body(frozen, agents)).json()["id"]
    started = client.post(f"/experiments/{experiment_id}/start")
    assert (started.status_code, started.json()["state"]) == (202, "running")
    again = client.post(f"/experiments/{experiment_id}/start")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "invalid_state")
    assert client.get("/experiments", params={"state": "running"}).json()["total"] == 1
    cancelled = client.post(f"/experiments/{experiment_id}/cancel")
    assert (cancelled.status_code, cancelled.json()["state"]) == (202, "cancelled")


def test_every_refusal_uses_the_same_error_envelope(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    assert client.post("/experiments", json=_body(frozen, agents)).status_code == 201
    duplicate = client.post("/experiments", json=_body(frozen, agents))
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "name_taken")
    missing = client.get(f"/experiments/{uuid.uuid4()}")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found")
    unknown_agent = client.post(
        "/experiments", json=_body(frozen, agents, name="other", agent_config_ids=[str(uuid.uuid4())])
    )
    assert (unknown_agent.status_code, unknown_agent.json()["error"]["code"]) == (409, "unknown_agent")
    assert client.post("/experiments", json=_body(frozen, agents, name="bad/name")).status_code == 422
    assert (
        client.post("/experiments", json=_body(frozen, agents, name="x", attempts_per_task=0)).status_code
        == 422
    )


def test_a_graded_attempt_shows_its_scores_while_unreported_cost_stays_null(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = create_experiment(session, "graded", frozen.id, [agents["oracle"].id], 1)
    start_experiment(session, experiment.id)
    job = claim(session)
    assert job is not None
    transition(session, Attempt, job.attempt_id, "running")
    scores = {"fixes-the-bug": 1.0, "no-regressions": 1.0, "tests-untouched": 1.0, "in-scope": 1.0}
    record(session, job.id, TrialOutcome(rewards=scores))
    session.commit()

    run = client.get(f"/experiments/{experiment.id}").json()["runs"][0]
    attempt = run["attempts"][0]
    assert (run["graded"], run["solved"], run["solved_rate"]) == (1, 1, 1.0)
    assert attempt["solved"] is True
    assert attempt["scores"] == scores
    assert attempt["cost_usd"] is None and attempt["n_input_tokens"] is None


def test_validation_failures_and_unknown_routes_use_the_envelope_too(
    frozen: DatasetVersion, agents: Agents
) -> None:
    bad_limit = client.get("/agents", params={"limit": 0})
    assert (bad_limit.status_code, bad_limit.json()["error"]["code"]) == (422, "invalid_request")
    assert "limit" in bad_limit.json()["error"]["message"]
    bad_id = client.get("/experiments/not-a-uuid")
    assert (bad_id.status_code, bad_id.json()["error"]["code"]) == (422, "invalid_request")
    bad_body = client.post("/experiments", json=_body(frozen, agents, attempts_per_task=0))
    assert (bad_body.status_code, bad_body.json()["error"]["code"]) == (422, "invalid_request")
    unknown = client.get("/no-such-route")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "not_found")
    wrong_method = client.delete("/experiments")
    assert (wrong_method.status_code, wrong_method.json()["error"]["code"]) == (405, "method_not_allowed")


def test_a_change_is_committed_before_the_response_is_sent(frozen: DatasetVersion, agents: Agents) -> None:
    """A client that reads right after a write must see it: the commit may not wait for the response."""
    order: list[str] = []
    real_commit = Session.commit

    def tracking_commit(self: Session) -> None:
        order.append("commit")
        real_commit(self)

    Session.commit = tracking_commit  # type: ignore[method-assign]
    try:
        with client.stream("POST", "/experiments", json=_body(frozen, agents, name="ordered")) as response:
            order.append("response started")
            response.read()
    finally:
        Session.commit = real_commit  # type: ignore[method-assign]
    assert order.index("commit") < order.index("response started")
