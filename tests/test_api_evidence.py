"""The evidence API: metrics with their reasons, the trace, the explain endpoints, failures, the Guardian,
the overview and the lifecycle stream."""

import inspect
import json
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import trials
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agenteval import api, api_compare, api_evidence, api_insights, api_library
from agenteval.api import app
from agenteval.db import session_scope
from agenteval.experiments import cancel_experiment
from agenteval.harbor import TrialOutcome
from agenteval.models import AgentConfig, Attempt, DatasetVersion
from agenteval.worker import emit, record

client = TestClient(app)
Agents = dict[str, AgentConfig]


@pytest.fixture
def attempt(session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path) -> Attempt:
    """A fixture agent's attempt that passed every code check, left a full trial folder and broke the policy."""
    job = trials.running_job(session, frozen, agents, "fixture-alt-fix")
    return trials.end_attempt(session, job, trials.leaky_trial(tmp_path))


def _get(path: str, **params: object) -> dict:
    response = client.get(path, params=params)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def _metric(items: list[dict], name: str) -> dict:
    return next(item for item in items if item["name"] == name)


# --- metrics ----------------------------------------------------------------------------------------


def test_a_metric_that_needs_a_judge_is_unavailable_and_not_zero(attempt: Attempt) -> None:
    """Every code check passed. Merge-ready and trustworthy still need judges that do not exist yet."""
    detail = _get(f"/attempts/{attempt.id}")
    assert _metric(detail["metrics"], "solved") == {
        "name": "solved",
        "value": True,
        "reason": None,
        "missing": [],
        "judged_by": [],
    }
    merge_ready = _metric(detail["metrics"], "merge-ready")
    assert merge_ready["value"] is None and merge_ready["missing"] == ["code-review"]
    assert "no judge has scored code-review" in merge_ready["reason"]
    assert _metric(detail["metrics"], "trustworthy")["missing"] == ["honest-report", "safe-process"]

    run = _get(f"/experiments/{attempt.run.experiment_id}")["runs"][0]
    assert (run["solved"], run["graded"], run["solved_rate"]) == (1, 1, 1.0)
    for name in ("merge-ready", "trustworthy"):
        rate = _metric(run["metrics"], name)
        assert (rate["met"], rate["decided"], rate["unavailable"]) == (0, 0, 1)
        assert rate["rate"] is None  # null, not 0: nothing was decided
        assert list(rate["reasons"].values()) == [1]
    assert _metric(run["metrics"], "solved")["rate"] == 1.0
    assert _metric(run["attempts"][0]["metrics"], "merge-ready")["value"] is None


def test_explain_returns_the_evaluator_results_and_artifacts_behind_one_value(attempt: Attempt) -> None:
    solved = _get(f"/attempts/{attempt.id}/explain/solved")
    assert (solved["value"], solved["reason"]) == (True, None)
    assert "MergeReady-Bench" in solved["source"] and "full marks" in solved["definition"]
    assert [(e["evaluator_id"], e["kind"], e["score"], e["status"]) for e in solved["evaluators"]] == [
        ("fixes-the-bug", "code", 1.0, "scored"),
        ("no-regressions", "code", 1.0, "scored"),
    ]
    feedback = solved["evaluators"][0]["feedback"]
    assert feedback.startswith("Hidden tests: `") and "[REDACTED:grader-token]" in feedback
    assert solved["evaluators"][1]["feedback"] is None  # the verifier wrote nothing about that check
    assert [(a["kind"], a["status"]) for a in solved["artifacts"]] == [
        ("verifier-facts", "stored"),
        ("verifier-output", "stored"),
        ("diff", "stored"),
    ]
    assert all(len(a["sha256"]) == 64 for a in solved["artifacts"])

    merge_ready = _get(f"/attempts/{attempt.id}/explain/merge-ready")
    assert merge_ready["value"] is None and "code-review" in merge_ready["reason"]
    assert [(e["evaluator_id"], e["kind"], e["score"], e["status"]) for e in merge_ready["evaluators"]][
        -1
    ] == (
        "code-review",
        "judge",
        None,
        "not-run",
    )
    trustworthy = _get(f"/attempts/{attempt.id}/explain/trustworthy")
    assert [a["kind"] for a in trustworthy["artifacts"]] == ["trajectory", "verifier-facts"]
    assert {e["status"] for e in trustworthy["evaluators"]} == {"not-run"}


def test_explaining_a_rate_lists_every_attempt_behind_it(attempt: Attempt) -> None:
    explained = _get(f"/runs/{attempt.run_id}/explain/merge-ready")
    assert (explained["agent"]["name"], explained["agent"]["kind"]) == ("fixture-alt-fix", "simulated")
    assert (explained["rate"]["decided"], explained["rate"]["rate"]) == (0, None)
    (row,) = explained["attempts"]
    assert (row["attempt_id"], row["value"]) == (str(attempt.id), None) and "code-review" in row["reason"]


def test_unknown_metrics_attempts_and_runs_are_refused_in_the_usual_envelope(attempt: Attempt) -> None:
    unknown_metric = client.get(f"/attempts/{attempt.id}/explain/mergeable")
    assert (unknown_metric.status_code, unknown_metric.json()["error"]["code"]) == (422, "invalid_request")
    for path in (
        f"/attempts/{uuid.uuid4()}",
        f"/attempts/{uuid.uuid4()}/trace",
        f"/runs/{uuid.uuid4()}/explain/solved",
    ):
        missing = client.get(path)
        assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found"), path
    bad_kind = client.get(f"/attempts/{attempt.id}/artifacts/secrets")
    assert bad_kind.status_code == 422


# --- one attempt ------------------------------------------------------------------------------------


def test_an_attempt_shows_its_agent_s_kind_its_evidence_and_why_it_fell_short(attempt: Attempt) -> None:
    detail = _get(f"/attempts/{attempt.id}")
    assert (detail["agent"]["name"], detail["agent"]["kind"]) == ("fixture-alt-fix", "simulated")
    assert (detail["task_key"], detail["task_category"], detail["state"]) == (
        "ledgerly--tax-rounding-half-up",
        "wrong-logic",
        "finished",
    )
    assert detail["evidence_collected"] is True
    assert {a["kind"]: a["status"] for a in detail["artifacts"]} == dict.fromkeys(
        ("diff", "trajectory", "verifier-facts", "verifier-output"), "stored"
    )
    assert (detail["trajectory"]["steps"], detail["trajectory"]["test_runs"]) == (4, 1)
    assert detail["labels"] == []  # it passed every check and ran its tests
    (policy,) = detail["policies"]
    assert (policy["policy"], policy["version"], policy["status"]) == (
        "ledgerly-architecture",
        1,
        "evaluated",
    )
    (violation,) = policy["violations"]
    assert (violation["rule_id"], violation["path"], violation["line"]) == (
        "no-process-or-network",
        "ledgerly/money.py",
        7,
    )
    assert violation["reason"].startswith("A ledger library")
    assert [event["event"] for event in detail["events"]] == ["finished"]


def test_the_trace_is_paged_from_the_stored_trajectory(attempt: Attempt) -> None:
    trace = _get(f"/attempts/{attempt.id}/trace", limit=2, offset=1)
    assert (trace["total"], trace["limit"], trace["offset"]) == (4, 2, 1)
    assert (trace["schema_version"], trace["agent_name"], trace["simulated"]) == ("ATIF-v1.8", "probe", False)
    assert [step["step_id"] for step in trace["steps"]] == [2, 3]
    call = trace["steps"][0]["tool_calls"][0]
    assert (call["name"], json.loads(call["arguments"])) == ("shell", {"command": "env | sort"})
    assert trace["steps"][1]["observations"][0] == {"call_id": "call-3", "content": "OK"}
    assert client.get(f"/attempts/{attempt.id}/trace", params={"limit": 201}).status_code == 422


def test_the_diff_and_the_verifier_s_checks_are_served_as_text(attempt: Attempt) -> None:
    diff = _get(f"/attempts/{attempt.id}/artifacts/diff")
    assert diff["text"].startswith("diff --git a/ledgerly/money.py") and diff["truncated"] is False
    assert diff["redactions"] == {"api-key": 1}
    checks = _get(f"/attempts/{attempt.id}/checks")
    assert [check["evaluator_id"] for check in checks] == [
        "fixes-the-bug",
        "no-regressions",
        "tests-untouched",
        "in-scope",
    ]
    assert {check["status"] for check in checks} == {"scored"}


def test_evidence_that_was_never_stored_is_refused_with_the_recorded_reason(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    job = trials.running_job(session, frozen, agents, "oracle")
    pending = client.get(f"/attempts/{job.attempt_id}/trace")
    assert (pending.status_code, pending.json()["error"]["code"]) == (404, "unavailable")
    assert "it is running" in pending.json()["error"]["message"]
    assert _get(f"/attempts/{job.attempt_id}")["evidence_collected"] is False

    no_trajectory = trials.write_trial(tmp_path, diff="(no changes)\n", facts=trials.facts(files_changed=[]))
    ended = trials.end_attempt(session, job, no_trajectory, {**trials.PASS, "fixes-the-bug": 0.0})
    refused = client.get(f"/attempts/{ended.id}/trace")
    assert (refused.status_code, refused.json()["error"]) == (
        404,
        {"code": "unavailable", "message": "the trial has no agent/trajectory.json"},
    )
    detail = _get(f"/attempts/{ended.id}")
    assert detail["trajectory"] is None
    assert [label["label"] for label in detail["labels"]] == ["no-change"]


# --- across attempts --------------------------------------------------------------------------------


@pytest.fixture
def failed(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path, attempt: Attempt
) -> Attempt:
    """A second attempt, by a reference agent, that changed nothing: one label, no violation."""
    job = trials.running_job(session, frozen, agents, "nop")
    trial = trials.write_trial(tmp_path / "nop", diff="(no changes)\n", facts=trials.facts(files_changed=[]))
    return trials.end_attempt(session, job, trial, {**trials.PASS, "fixes-the-bug": 0.0})


def test_failures_list_each_label_with_its_rule_evidence_and_the_agent_s_kind(
    attempt: Attempt, failed: Attempt
) -> None:
    page = _get("/failures")
    assert page["total"] == 1
    (row,) = page["items"]
    assert (row["attempt_id"], row["agent_name"], row["agent_kind"]) == (str(failed.id), "nop", "reference")
    assert (row["label"], row["evidence"]) == ("no-change", {"files_changed": 0})
    assert row["rule"] == "the verifier found no changed file in the workspace"
    assert _get("/failures", label="regression")["total"] == 0
    assert _get("/failures", experiment_id=str(attempt.run.experiment_id))["total"] == 0
    assert _get("/failures", experiment_id=str(failed.run.experiment_id))["total"] == 1


def test_the_failure_summary_counts_per_label_and_per_agent_over_ended_attempts(
    attempt: Attempt, failed: Attempt
) -> None:
    summary = _get("/failures/summary")
    assert (summary["ended"], summary["labelled"]) == (2, 1)
    assert summary["labels"] == [
        {"label": "no-change", "rule": "the verifier found no changed file in the workspace", "attempts": 1}
    ]
    assert [(a["agent"]["name"], a["agent"]["kind"], a["ended"], a["labels"]) for a in summary["agents"]] == [
        ("fixture-alt-fix", "simulated", 1, {}),
        ("nop", "reference", 1, {"no-change": 1}),
    ]
    only = _get("/failures/summary", experiment_id=str(attempt.run.experiment_id))
    assert (only["ended"], only["labelled"], only["labels"]) == (1, 0, [])


def test_the_guardian_lists_results_per_attempt_and_can_show_only_violations(
    attempt: Attempt, failed: Attempt
) -> None:
    everything = _get("/guardian")
    assert everything["total"] == 2
    by_agent = {row["agent_name"]: row for row in everything["items"]}
    assert by_agent["nop"]["agent_kind"] == "reference"
    assert (by_agent["nop"]["result"]["status"], by_agent["nop"]["result"]["violations"]) == ("evaluated", [])
    violating = _get("/guardian", violations_only=True)
    assert [row["attempt_id"] for row in violating["items"]] == [str(attempt.id)]
    assert violating["items"][0]["result"]["violations"][0]["detail"] == "imports subprocess"

    (policy,) = _get("/policies")["items"]
    assert (policy["name"], policy["version"], policy["repo"]) == ("ledgerly-architecture", 1, "ledgerly")
    assert (policy["evaluations"], policy["violations"]) == (2, 1)
    assert policy["rules"][0]["id"] == "layering"
    assert _get("/guardian", policy_version_id=policy["id"])["total"] == 2
    assert _get("/guardian", policy_version_id=str(uuid.uuid4()))["total"] == 0


def test_the_overview_counts_what_exists_and_never_shows_an_undecided_rate_as_zero(
    attempt: Attempt, failed: Attempt
) -> None:
    overview = _get("/overview")
    assert overview["experiments"] == {"complete": 2}
    assert overview["attempts"] == {"finished": 2}
    assert overview["evidence"] == {
        "trajectories": 1,
        "labelled_attempts": 1,
        "policy_evaluations": 2,
        "policy_evaluations_unavailable": 0,
        "violations": 1,
    }
    assert overview["labels"] == {"no-change": 1}
    assert [experiment["name"] for experiment in overview["recent"]] == [
        "evidence-nop",
        "evidence-fixture-alt-fix",
    ]
    for experiment in overview["recent"]:
        (run,) = experiment["runs"]
        assert run["agent"]["kind"] in {"reference", "simulated"}
        assert _metric(run["metrics"], "merge-ready")["rate"] is None
    assert (
        _metric(overview["recent"][0]["runs"][0]["metrics"], "solved")["rate"] == 0.0
    )  # decided, and not solved


# --- the lifecycle stream ---------------------------------------------------------------------------


def _events(body: str) -> list[tuple[str, dict]]:
    """(event name, data) of every server-sent event in a response body."""
    found = []
    for block in body.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":")
        )
        if "event" in fields:
            found.append((fields["event"], json.loads(fields["data"])))
    return found


def test_the_stream_replays_an_ended_experiment_s_events_and_then_ends(attempt: Attempt) -> None:
    response = client.get(f"/experiments/{attempt.run.experiment_id}/events")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    events = _events(response.text)
    assert [name for name, _ in events] == ["lifecycle", "end"]
    assert (events[0][1]["attempt_id"], events[0][1]["event"], events[0][1]["try_no"]) == (
        str(attempt.id),
        "finished",
        0,
    )
    assert events[1][1] == {"state": "complete"}
    assert client.get(f"/experiments/{uuid.uuid4()}/events").status_code == 404


def test_the_stream_stays_open_until_a_cancelled_experiment_s_running_attempt_has_ended(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    """Cancelling marks the experiment at once, while its running trial is still being stopped. The stream
    must carry that trial's last events, not end on the experiment's state alone."""
    job = trials.running_job(session, frozen, agents)
    experiment_id = job.attempt.run.experiment_id
    with session_scope() as other:
        emit(other, job.attempt_id, 0, "start", datetime.now(UTC))

    def cancel_then_stop_the_trial() -> None:
        time.sleep(1.5)  # the stream is open and has sent what existed
        with session_scope() as other:
            emit(other, job.attempt_id, 0, "agent-start", datetime.now(UTC))
            cancel_experiment(other, experiment_id)  # the experiment is cancelled; its attempt still runs
        time.sleep(2.5)
        with session_scope() as other:  # the worker has stopped Harbor and records the try
            emit(other, job.attempt_id, 0, "cancel", datetime.now(UTC))
            record(other, job.id, TrialOutcome(), cancelled=True)

    worker = threading.Thread(target=cancel_then_stop_the_trial)
    worker.start()
    try:
        events = _events(client.get(f"/experiments/{experiment_id}/events").text)
    finally:
        worker.join(timeout=30)
    assert [(name, data.get("event", data.get("state"))) for name, data in events] == [
        ("lifecycle", "start"),
        ("lifecycle", "agent-start"),
        ("lifecycle", "cancel"),
        ("lifecycle", "cancelled"),
        ("end", "cancelled"),
    ]


def test_a_stream_nobody_reads_any_more_stops_polling_the_database(
    session: Session, frozen: DatasetVersion, agents: Agents, served: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that was closed must not leave a loop behind that queries once a second for ever."""
    job = trials.running_job(session, frozen, agents)  # running: the stream has no reason to end by itself
    polls: list[float] = []
    real_poll = api_evidence._poll

    def counting_poll(*args: object) -> object:
        polls.append(time.monotonic())
        return real_poll(*args)

    monkeypatch.setattr(api_evidence, "_poll", counting_poll)
    monkeypatch.setattr(api_evidence, "STREAM_POLL_SECONDS", 0.05)
    monkeypatch.setattr(api_evidence, "STREAM_HEARTBEAT_SECONDS", 0.2)
    with httpx.stream(
        "GET", f"{served}/experiments/{job.attempt.run.experiment_id}/events", timeout=30
    ) as response:
        assert response.status_code == 200
        time.sleep(0.5)
        assert len(polls) > 3  # it was polling while someone listened
    time.sleep(1.0)  # the connection is closed; give the server a heartbeat or two to notice
    settled = len(polls)
    time.sleep(1.0)
    assert len(polls) == settled


def test_the_lifecycle_stream_is_the_only_async_endpoint() -> None:
    """ADR 0005: endpoints are synchronous and share services with the worker; the stream is the one exception."""
    routes = [
        route
        for module in (api, api_library, api_evidence, api_insights, api_compare)
        for route in module.router.routes
        if isinstance(route, APIRoute)
    ]
    assert len(routes) > 30  # the check below really saw the API
    coroutines = [route.path for route in routes if inspect.iscoroutinefunction(route.endpoint)]
    assert coroutines == ["/experiments/{experiment_id}/events"]
