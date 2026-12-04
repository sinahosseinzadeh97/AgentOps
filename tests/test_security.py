"""Security acceptance for evidence: a secret an agent showed never reaches the database, the artifact
store or an API response, and the evidence endpoints serve nothing but the redacted store."""

import json
from pathlib import Path

import planted
import trials
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from agenteval.api import app
from agenteval.config import get_settings
from agenteval.models import AgentConfig, Attempt, DatasetVersion

client = TestClient(app)
Agents = dict[str, AgentConfig]
ARTIFACT_KINDS = ("trajectory", "diff", "verifier-facts", "verifier-output")
METRICS = ("solved", "merge-ready", "trustworthy")


def everything_in_the_database(session: Session) -> str:
    """Every row of every table, as text."""
    tables = session.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).all()
    return "\n".join(
        str(session.scalar(text(f"SELECT coalesce(json_agg(t)::text, '') FROM \"{table}\" t")))
        for table in tables
    )


def everything_in_the_artifact_store() -> str:
    store = get_settings().artifact_store
    return "\n".join(path.read_text(errors="replace") for path in sorted(store.rglob("*")) if path.is_file())


def everything_the_api_serves(attempt: Attempt) -> str:
    """The body of every endpoint that shows evidence, for one attempt and for the lists it appears in."""
    experiment_id = attempt.run.experiment_id
    paths = [
        f"/attempts/{attempt.id}",
        f"/attempts/{attempt.id}/trace?limit=200",
        f"/attempts/{attempt.id}/checks",
        *(f"/attempts/{attempt.id}/artifacts/{kind}" for kind in ARTIFACT_KINDS),
        *(f"/attempts/{attempt.id}/explain/{metric}" for metric in METRICS),
        *(f"/runs/{attempt.run_id}/explain/{metric}" for metric in METRICS),
        f"/experiments/{experiment_id}",
        f"/experiments/{experiment_id}/events",
        "/failures",
        "/failures/summary",
        "/guardian",
        "/policies",
        "/overview",
    ]
    bodies = []
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        bodies.append(response.text)
    return "\n".join(bodies)


def assert_nothing_leaked(session: Session, attempt: Attempt) -> None:
    served = everything_the_api_serves(attempt)
    stored = everything_in_the_artifact_store()
    for where, content in (
        ("the database", everything_in_the_database(session)),
        ("the artifact store", stored),
        ("an API response", served),
    ):
        assert planted.leaks(content) == [], where
        assert not [token for token in trials.GRADER_TOKENS if token in content], where
    # The evidence itself is there: it was redacted, not dropped.
    assert "[REDACTED:" in stored and "[REDACTED:" in served


def test_a_planted_secret_never_reaches_the_database_the_artifact_store_or_an_api_response(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    job = trials.running_job(session, frozen, agents)
    trial = trials.leaky_trial(tmp_path)
    left_by_the_trial = "\n".join(path.read_text() for path in trial.rglob("*") if path.is_file())
    assert sorted(planted.leaks(left_by_the_trial)) == sorted(
        planted.SECRETS
    )  # every secret really was shown
    assert all(token in left_by_the_trial for token in trials.GRADER_TOKENS)

    attempt = trials.end_attempt(session, job, trial, {**trials.PASS, "in-scope": 0.0})

    assert_nothing_leaked(session, attempt)
    trace = client.get(f"/attempts/{attempt.id}/trace").json()
    assert trace["redactions"]["api-key"] == 5 and trace["redactions"]["private-key"] == 1
    assert "OPENAI_API_KEY=[REDACTED:api-key]" in trace["steps"][1]["observations"][0]["content"]


def test_a_secret_in_a_file_name_is_redacted_wherever_that_name_is_repeated(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    """Names an agent chose travel further than file content: into change lists, labels and violations."""
    path = f"ledgerly/{planted.GITHUB_TOKEN}.py"
    diff = (
        f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
        "@@ -0,0 +1 @@\n+import subprocess\n"
    )
    facts = trials.facts(files_changed=[path], out_of_scope=[f"{planted.AWS_KEY_ID}.txt"])
    trial = trials.write_trial(tmp_path, trajectory=trials.trajectory(), diff=diff, facts=facts, output="")
    job = trials.running_job(session, frozen, agents)

    attempt = trials.end_attempt(session, job, trial, {**trials.PASS, "in-scope": 0.0})

    (violation,) = attempt.evaluations[0].violations
    assert (violation.path, violation.detail) == ("ledgerly/[REDACTED:api-key].py", "imports subprocess")
    assert attempt.labels[0].evidence["files"] == ["[REDACTED:api-key].txt"]
    assert_nothing_leaked(session, attempt)


def test_the_api_serves_evidence_only_from_the_redacted_store_never_from_the_trial_folder(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    job = trials.running_job(session, frozen, agents)
    trial = trials.leaky_trial(tmp_path)
    attempt = trials.end_attempt(session, job, trial)
    assert attempt.trial_dir == str(trial)  # the raw folder is known, and still holds the secrets
    assert planted.OPENAI_KEY in (trial / "agent/trajectory.json").read_text()

    for path in trial.rglob("*"):  # whatever happens to the raw folder afterwards changes nothing served
        if path.is_file():
            path.write_text(json.dumps({"replaced": planted.OPENAI_KEY}))
    served = everything_the_api_serves(attempt)
    assert planted.OPENAI_KEY not in served and "replaced" not in served


def test_an_artifact_changed_on_disk_is_refused_instead_of_being_served(
    session: Session, frozen: DatasetVersion, agents: Agents, tmp_path: Path
) -> None:
    job = trials.running_job(session, frozen, agents)
    attempt = trials.end_attempt(session, job, trials.leaky_trial(tmp_path))
    stored = get_settings().artifact_store / str(attempt.id) / "t0"
    (stored / "diff.patch").write_text(f"+API_KEY = {planted.OPENAI_KEY}\n")
    (stored / "trajectory.json").unlink()
    (stored / "trajectory.json").symlink_to(
        tmp_path / "trial/agent/trajectory.json"
    )  # the raw, unredacted file

    for path in (f"/attempts/{attempt.id}/artifacts/diff", f"/attempts/{attempt.id}/trace"):
        refused = client.get(path)
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "artifact_changed"), path
        assert planted.OPENAI_KEY not in refused.text
    assert (
        client.get(f"/attempts/{attempt.id}/artifacts/verifier-output").status_code == 200
    )  # the rest still is
