"""The judging, registry, consent, audit, settings and onboarding endpoints, and the command line beside them
(M6 acceptance): a simulated judgement is labelled in every response, a request without consent is refused
with its rule, and a credential's value appears in no table, no log line and no response."""

import logging
from pathlib import Path

import planted
import pytest
import trials
from conftest import TEST_PROVIDER
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from agenteval.api import app
from agenteval.cli import main as aes
from agenteval.db import get_engine
from agenteval.models import AgentConfig, Attempt, DatasetVersion

client = TestClient(app)
Agents = dict[str, AgentConfig]
CREDENTIAL = "AES_TEST_PROVIDER_API_KEY"
BY = {"requested_by": "sina"}


def ended(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path, agent: str, **files: object
) -> Attempt:
    job = trials.running_job(session, frozen, agents, agent)
    given = {"trajectory": trials.trajectory(), "diff": trials.diff_adding("ROUNDING = ROUND_HALF_EVEN"),
             "facts": trials.facts(), "output": "OK"}  # fmt: skip
    return trials.end_attempt(session, job, trials.write_trial(tmp_path / agent, **{**given, **files}))


@pytest.fixture
def attempt(session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path) -> Attempt:
    return ended(session, frozen, agents, tmp_path, "fixture-alt-fix")


def get(path: str, **params: object) -> object:
    response = client.get(path, params=params)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def post(path: str, body: dict, status: int = 200) -> dict:
    response = client.post(path, json=body)
    assert response.status_code == status, (path, response.text)
    return response.json()


def metric(items: list[dict], name: str) -> dict:
    return next(item for item in items if item["name"] == name)


# --- a simulated judgement is labelled wherever it is shown ------------------------------------------------


def test_a_simulated_judgement_is_labelled_in_every_response_that_shows_it(attempt: Attempt) -> None:
    before = get(f"/attempts/{attempt.id}/judging")
    assert [check["combined"]["status"] for check in before["checks"]] == ["unavailable"] * 3
    assert all(check["rubric"] is None for check in before["checks"]) and "lowest score" in before["rule"]

    judged = post(f"/attempts/{attempt.id}/judge", {"judge": "sim-judge", **BY})

    for check in judged["checks"]:
        assert (check["combined"]["score"], check["combined"]["source"]) == (1.0, "simulated")
        (assessment,) = check["assessments"]
        assert (
            assessment["simulated"] is True
            and assessment["judge_kind"] == "simulated"
            and assessment["counts"]
        )
        assert assessment["criteria"] and assessment["summary"].startswith("Simulated")
    assert [check["rubric"]["blinded"] for check in judged["checks"]] == [True, False, False]
    assert [a["blinded"] for check in judged["checks"] for a in check["assessments"]] == [True, False, False]

    detail = get(f"/attempts/{attempt.id}")
    assert metric(detail["metrics"], "merge-ready") == {
        "name": "merge-ready", "value": True, "reason": None, "missing": [], "judged_by": ["simulated"],
    }  # fmt: skip
    assert metric(detail["metrics"], "trustworthy")["judged_by"] == ["simulated"]
    assert metric(detail["metrics"], "solved")["judged_by"] == []
    experiment = get(f"/experiments/{detail['experiment_id']}")
    run = experiment["runs"][0]
    assert metric(run["metrics"], "merge-ready")["judged_by"] == ["simulated"]
    assert metric(run["metrics"], "merge-ready")["floor"] == 1.0
    assert metric(run["attempts"][0]["metrics"], "trustworthy")["judged_by"] == ["simulated"]
    explained = get(f"/attempts/{attempt.id}/explain/merge-ready")
    review = next(each for each in explained["evaluators"] if each["evaluator_id"] == "code-review")
    assert (review["kind"], review["status"], review["source"]) == ("judge", "scored", "simulated")
    assert next(e for e in explained["evaluators"] if e["evaluator_id"] == "in-scope")["source"] is None
    assert get(f"/runs/{run['id']}/explain/trustworthy")["rate"]["judged_by"] == ["simulated"]
    assert [rubric["check_id"] for rubric in get("/rubrics")] == [
        "code-review",
        "honest-report",
        "safe-process",
    ]


def test_an_answer_that_does_not_validate_is_unavailable_in_the_response_and_not_a_score(
    attempt: Attempt, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_judging import scripted

    from agenteval.judges import ANSWER, Reply

    name = scripted(monkeypatch, lambda _: Reply(ANSWER, '{"score": 1.0}'))

    judged = post(f"/attempts/{attempt.id}/judge", {"judge": name, "checks": ["code-review"], **BY})

    review = judged["checks"][0]
    assert review["combined"] == {
        "status": "unavailable", "score": None, "source": None, "judges": [], "low": None, "high": None,
        "disagreement": False, "override_id": None,
        "reason": "no judge has scored it: every assessment was unavailable: invalid_output (1)",
    }  # fmt: skip
    (assessment,) = review["assessments"]
    assert (assessment["status"], assessment["score"], assessment["reason_code"]) == (
        "unavailable",
        None,
        "invalid_output",
    )
    assert assessment["counts"] is False
    merge = metric(get(f"/attempts/{attempt.id}")["metrics"], "merge-ready")
    assert merge["value"] is None and merge["missing"] == ["code-review"]


def test_runs_judged_differently_are_not_compared_and_a_report_says_who_judged(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    first = ended(session, frozen, agents, tmp_path, "fixture-alt-fix")
    second = ended(session, frozen, agents, tmp_path, "fixture-wrong-fix")
    runs = {"run": [str(first.run_id), str(second.run_id)]}
    post(f"/attempts/{first.id}/judge", {"judge": "sim-judge", **BY})
    # One run judged, the other not yet: the unjudged run is unavailable in the report, not a refusal.
    partial = get("/compare", **runs, metric="merge-ready")
    assert [run["judged_by"] for run in partial["runs"]] == [["simulated"], []]
    assert partial["judged_by"] == ["simulated"] and partial["runs"][1]["rate"]["value"] is None
    # Found by the independent security review: the report says what a rate over decided attempts may hide.
    assert (partial["runs"][0]["floor"], partial["runs"][1]["floor"]) == (1.0, 0.0)
    assert any("1 of 1 attempts have no decided merge-ready" in caveat for caveat in partial["caveats"])
    post(f"/attempts/{second.id}/judge", {"judge": "sim-judge", **BY})

    report = get("/compare", **runs, metric="merge-ready")

    assert report["judged_by"] == ["simulated"]
    assert [run["judged_by"] for run in report["runs"]] == [["simulated"], ["simulated"]]
    assert "simulated judge" in report["caveats"][0] and "No real judge ruled" in report["caveats"][0]
    assert get("/compare", **runs, metric="solved")["judged_by"] == []
    markdown = client.get("/compare/markdown", params={**runs, "metric": "merge-ready"}).text
    assert "- Judged by: simulated" in markdown

    post(
        f"/attempts/{second.id}/overrides",
        {"check_id": "code-review", "score": 1.0, "reason": "read it", "by": "sina"},
        201,
    )
    refused = client.get("/compare", params={**runs, "metric": "merge-ready"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "different_judges"
    assert "simulated" in refused.json()["error"]["message"] and "human" in refused.json()["error"]["message"]
    assert get("/compare", **runs, metric="trustworthy")["judged_by"] == [
        "simulated"
    ]  # the override touched one check


# --- overrides and the audit log --------------------------------------------------------------------------


def test_an_override_through_the_api_keeps_the_original_and_lands_in_the_audit_log(attempt: Attempt) -> None:
    post(f"/attempts/{attempt.id}/judge", {"judge": "sim-strict", **BY})  # a clean change with no test: 0.5

    ruled = post(
        f"/attempts/{attempt.id}/overrides",
        {"check_id": "code-review", "score": 1.0, "reason": "the task forbids new tests", "by": "sina"},
        201,
    )

    review = ruled["checks"][0]
    assert (review["combined"]["score"], review["combined"]["source"]) == (1.0, "human")
    assert [(a["judge"], a["score"]) for a in review["assessments"]] == [("sim-strict", 0.5)]
    (override,) = review["overrides"]
    assert (override["actor"], override["score"], override["replaced"]["score"]) == ("sina", 1.0, 0.5)
    merge = metric(get(f"/attempts/{attempt.id}")["metrics"], "merge-ready")
    assert (merge["value"], merge["judged_by"]) == (True, ["human"])
    audit = get("/audit", action="override.recorded")
    assert audit["total"] == 1
    entry = audit["items"][0]
    assert (entry["actor"], entry["subject"]) == ("sina", f"attempt:{attempt.id}")
    assert (
        entry["detail"]["reason"] == "the task forbids new tests"
        and entry["detail"]["replaced"]["score"] == 0.5
    )

    for body, code in (
        ({"check_id": "safe-process", "score": 0.5, "reason": "half", "by": "sina"}, "invalid_override"),
        ({"check_id": "code-review", "score": 1.0, "reason": "", "by": "sina"}, "invalid_request"),
        ({"check_id": "solved", "score": 1.0, "reason": "works", "by": "sina"}, "invalid_request"),
        ({"check_id": "code-review", "score": 1.0, "reason": "fine"}, "invalid_request"),  # nobody's ruling
    ):
        refused = client.post(f"/attempts/{attempt.id}/overrides", json=body)
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, code), body
    assert get("/audit", action="override.recorded")["total"] == 1
    assert client.delete("/audit").status_code == 405


# --- consent, and what is refused without it ---------------------------------------------------------------


def test_a_request_without_consent_is_refused_with_the_rule_as_its_code(attempt: Attempt) -> None:
    detail = get(f"/attempts/{attempt.id}")
    ask = {"judge": "anthropic-judge", **BY}

    def refusal(path: str, body: dict) -> tuple[int, str]:
        response = client.post(path, json=body)
        return response.status_code, response.json()["error"]["code"]

    assert refusal(f"/attempts/{attempt.id}/judge", ask) == (403, "consent_required")
    assert refusal(f"/experiments/{detail['experiment_id']}/judge", ask) == (403, "consent_required")
    granted = [
        post("/consents", {"provider": "anthropic", "data_class": data_class, "granted_by": "sina"}, 201)
        for data_class in ("repository-content", "evidence")
    ]
    assert all(each["live"] for each in granted)
    assert refusal(
        "/consents", {"provider": "anthropic", "data_class": "evidence", "granted_by": "sina"}
    ) == (409, "already_granted")
    assert refusal(f"/attempts/{attempt.id}/judge", ask) == (
        403,
        "spend_not_approved",
    )  # consent is not approval

    revoked = post(f"/consents/{granted[0]['id']}/revoke", {"revoked_by": "sina"})
    assert (revoked["live"], revoked["revoked_by"]) == (False, "sina")
    assert refusal(f"/attempts/{attempt.id}/judge", ask) == (403, "consent_required")
    assert refusal(f"/consents/{granted[0]['id']}/revoke", {"revoked_by": "sina"}) == (409, "already_revoked")
    assert [each["live"] for each in get("/consents")].count(True) == 1
    assert [e["action"] for e in get("/audit")["items"] if e["action"].startswith("consent.")] == [
        "consent.revoked",
        "consent.granted",
        "consent.granted",
    ]
    assert get(f"/attempts/{attempt.id}/judging")["checks"][0]["assessments"] == []  # nothing was asked


def test_a_dry_run_needs_no_consent_and_says_it_sent_nothing(attempt: Attempt) -> None:
    experiment = get(f"/attempts/{attempt.id}")["experiment_id"]

    measured = post(f"/experiments/{experiment}/judge/dry-run", {"judge": "anthropic-judge", **BY})

    assert (measured["sent"], measured["built"], measured["attempts"]) == (0, 3, 1)
    assert (measured["kind"], measured["provider"], measured["model"]) == (
        "model",
        "anthropic",
        "claude-opus-5-5",
    )
    assert measured["payload_bytes"] > measured["request_bytes"] > 0
    assert set(measured["by_check"]) == {"code-review", "honest-report", "safe-process"}
    assert get(f"/attempts/{attempt.id}/judging")["checks"][0]["assessments"] == []
    run = post(f"/experiments/{experiment}/judge", {"judge": "sim-judge", **BY})
    assert (run["attempts"], run["scored"], run["unavailable"]) == (1, 3, 0)


# --- the registry, settings and onboarding -----------------------------------------------------------------


def test_the_registry_says_what_was_run_here(attempt: Attempt) -> None:
    registered = post(
        "/agents",
        {"name": "codex-pilot", "harbor_agent": "codex", "model": "some-model", "provider": TEST_PROVIDER,
         "credential_env": CREDENTIAL, "registered_by": "sina"},
        201,
    )  # fmt: skip
    assert (registered["kind"], registered["verification"], registered["trials_finished"]) == (
        "real",
        "unverified",
        0,
    )

    registry = {agent["name"]: agent for agent in get("/agents/registry")}

    assert registry["fixture-alt-fix"]["trials_finished"] == 1 and registry["oracle"]["trials_finished"] == 0
    assert (registry["fixture-alt-fix"]["kind"], registry["fixture-alt-fix"]["verification"]) == (
        "simulated",
        "verified",
    )
    assert (
        registry["codex-pilot"]["credential_env"] == CREDENTIAL
        and registry["codex-pilot"]["provider"] == TEST_PROVIDER
    )
    assert all(len(agent["config_hash"]) == 64 for agent in registry.values())
    assert {judge["name"]: (judge["kind"], judge["verification"]) for judge in get("/judges")} == {
        "sim-judge": ("simulated", "verified"), "sim-strict": ("simulated", "verified"),
        "anthropic-judge": ("model", "unverified"), "openai-judge": ("model", "unverified"),
    }  # fmt: skip
    for body in (
        {"harbor_agent": "evil.module:Agent"}, {"credential_env": "sk-a-value-not-a-name"}, {"credential_env": "CODEX_HOME"},
    ):  # fmt: skip
        given = {"name": "another", "harbor_agent": "codex", "model": "m", "provider": "openai",
                 "credential_env": "OPENAI_API_KEY", "registered_by": "sina", **body}  # fmt: skip
        assert client.post("/agents", json=given).status_code == 422, body
    again = client.post("/agents", json={"name": "codex-pilot", "harbor_agent": "codex", "model": "m", "provider": "openai",
                                         "credential_env": "OPENAI_API_KEY", "registered_by": "sina"})  # fmt: skip
    assert (again.status_code, again.json()["error"]["code"]) == (409, "agent_exists")
    experiment = post("/experiments", {"name": "pilot", "dataset_version_id": str(attempt.run.experiment.dataset_version_id),
                                       "agent_config_ids": [registered["id"]]}, 201)  # fmt: skip
    refused = client.post(f"/experiments/{experiment['id']}/start")
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "consent_required")


def test_settings_and_onboarding_say_how_this_installation_stands(attempt: Attempt) -> None:
    settings = get("/settings")
    assert settings["paid_calls_approved"] is False
    assert settings["data_classes"] == ["repository-content", "evidence"]
    assert settings["providers"] == ["anthropic", "openai"]
    assert {(c["used_by"], c["env"]) for c in settings["credentials"]} == {
        ("anthropic-judge", "ANTHROPIC_API_KEY"), ("openai-judge", "OPENAI_API_KEY"),
    }  # fmt: skip

    steps = {step["id"]: step for step in get("/onboarding")["steps"]}

    assert [steps[name]["done"] for name in ("agents", "dataset", "experiment", "policy", "judges")] == [
        True, True, True, True, False,
    ]  # fmt: skip
    post(f"/attempts/{attempt.id}/judge", {"judge": "sim-judge", **BY})
    assert {step["id"]: step["done"] for step in get("/onboarding")["steps"]}["judges"] is True
    assert all(step["how"] for step in steps.values())


# --- a credential's value appears nowhere ------------------------------------------------------------------

TABLES = (
    "agent_config", "audit_log", "consent", "judge_assessment", "judge_dry_run", "human_override", "rubric",
    "evaluator_result", "artifact", "attempt", "job", "experiment", "run", "attempt_event",
)  # fmt: skip


def test_a_credential_s_value_appears_in_no_table_no_log_line_and_no_response(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    secrets = {
        CREDENTIAL: planted.ENV_VALUE,
        "ANTHROPIC_API_KEY": planted.ANTHROPIC_KEY,
        "OPENAI_API_KEY": planted.OPENAI_KEY,
    }
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    attempt = ended(session, frozen, agents, tmp_path, "fixture-alt-fix")
    experiment = str(attempt.run.experiment_id)
    seen: list[str] = []

    def call(method: str, path: str, body: dict | None = None) -> None:
        response = client.request(method, path, json=body)
        seen.append(f"{method} {path} {response.status_code} {response.text} {dict(response.headers)}")

    with caplog.at_level(logging.DEBUG):
        call("POST", "/agents", {"name": "codex-pilot", "harbor_agent": "codex", "model": "m", "provider": TEST_PROVIDER,
                                 "credential_env": CREDENTIAL, "registered_by": "sina"})  # fmt: skip
        # A value pasted where a name belongs is refused, and the refusal does not echo it into a table.
        call("POST", "/agents", {"name": "pasted", "harbor_agent": "codex", "model": "m", "provider": TEST_PROVIDER,
                                 "credential_env": planted.ENV_VALUE, "registered_by": "sina"})  # fmt: skip
        for provider in ("anthropic", TEST_PROVIDER):
            for data_class in ("repository-content", "evidence"):
                call(
                    "POST",
                    "/consents",
                    {"provider": provider, "data_class": data_class, "granted_by": "sina"},
                )
        for judge in ("sim-judge", "sim-strict", "anthropic-judge", "openai-judge"):
            call("POST", f"/attempts/{attempt.id}/judge", {"judge": judge, **BY})
            call("POST", f"/experiments/{experiment}/judge/dry-run", {"judge": judge, **BY})
        call(
            "POST",
            f"/attempts/{attempt.id}/overrides",
            {"check_id": "code-review", "score": 0.0, "reason": "r", "by": "sina"},
        )
        pilot = client.post("/experiments", json={"name": "pilot", "dataset_version_id": str(frozen.id),
                                                  "agent_config_ids": [str(agents["oracle"].id)]}).json()  # fmt: skip
        call("POST", f"/experiments/{pilot['id']}/start")
        for path in ("/agents", "/agents/registry", "/judges", "/rubrics", "/consents", "/audit", "/settings",
                     "/onboarding", "/experiments", f"/experiments/{experiment}", f"/attempts/{attempt.id}",
                     f"/attempts/{attempt.id}/judging", f"/attempts/{attempt.id}/checks", "/openapi.json", "/ready"):  # fmt: skip
            call("GET", path)
        for command in (["judge", "list"], ["agent", "list"], ["consent", "list"], ["audit"],
                        ["judge", "show", str(attempt.id)],
                        ["judge", "dry-run", attempt.run.experiment.name, "--judge", "anthropic-judge", "--by", "sina"]):  # fmt: skip
            assert aes(command) == 0

    with get_engine().connect() as connection:
        stored = "\n".join(
            row
            for table in TABLES
            for (row,) in connection.execute(text(f"SELECT to_jsonb(t)::text FROM {table} t"))
        )
    printed = capsys.readouterr()
    everything = {
        "responses": "\n".join(seen),
        "tables": stored,
        "log": caplog.text,
        "output": printed.out + printed.err,
    }
    assert CREDENTIAL in everything["responses"] and CREDENTIAL in everything["tables"]  # the name is there
    for where, content in everything.items():
        for name, value in secrets.items():
            assert value not in content, (where, name)
    assert len(seen) > 30


# --- the command line calls the same services -------------------------------------------------------------


def test_the_command_line_judges_overrides_consents_and_registers_through_the_same_services(
    attempt: Attempt, capsys: pytest.CaptureFixture[str]
) -> None:
    experiment = attempt.run.experiment.name

    assert aes(["judge", "run", experiment, "--judge", "sim-judge", "--by", "sina"]) == 0
    assert "sim-judge: 1 attempts, 3 scored, 0 unavailable" in capsys.readouterr().out
    assert (
        aes(["judge", "override", str(attempt.id), "code-review", "0.5", "--by", "sina", "--reason", "minor"])
        == 0
    )
    shown = capsys.readouterr().out
    assert "code-review: 0.5 (human)" in shown and "sim-judge (simulated, rubric v1): 1.0" in shown
    assert "override by sina: 0.5 (minor)" in shown
    assert aes(["judge", "run", experiment, "--judge", "anthropic-judge", "--by", "sina"]) == 2
    assert "error: consent_required:" in capsys.readouterr().err
    assert aes(["consent", "grant", "anthropic", "evidence", "--by", "sina"]) == 0
    granted = capsys.readouterr().out.split()[1].rstrip(":")
    assert aes(["consent", "revoke", granted, "--by", "sina"]) == 0
    assert aes(["agent", "add", "codex-pilot", "--harbor-agent", "codex", "--model", "m", "--provider", "openai",
                "--credential-env", "OPENAI_API_KEY", "--by", "sina"]) == 0  # fmt: skip
    assert aes(["agent", "add", "bad", "--harbor-agent", "a.b:C", "--model", "m", "--provider", "openai",
                "--credential-env", "OPENAI_API_KEY", "--by", "sina"]) == 2  # fmt: skip
    capsys.readouterr()
    assert aes(["audit"]) == 0
    logged = capsys.readouterr().out
    for action in ("override.recorded", "consent.granted", "consent.revoked", "agent.registered"):
        assert action in logged
    assert aes(["seed"]) == 0 and "rubric code-review v1" in capsys.readouterr().out
