"""Evidence ingest and storage: what a trial left is kept redacted beside its result, and what it did not
leave is recorded as unavailable with the reason."""

import dataclasses
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import planted
import pytest
import trials
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agenteval import evidence as evidence_store
from agenteval.config import get_settings
from agenteval.evidence import PolicyResult
from agenteval.guardian import Violation, add_policy, read_policy
from agenteval.harbor import TrialOutcome
from agenteval.models import (
    AgentConfig,
    Artifact,
    Attempt,
    AttemptEvent,
    DatasetVersion,
    EvaluatorResult,
    FailureLabel,
    Job,
    PolicyEvaluation,
    PolicyVersion,
)
from agenteval.worker import MAX_TRIES, gather, record, relay_events

Agents = dict[str, AgentConfig]
STORE = get_settings().artifact_store


@pytest.fixture
def job(session: Session, frozen: DatasetVersion, agents: Agents) -> Job:
    return trials.running_job(session, frozen, agents)


def _artifacts(attempt: Attempt) -> dict[str, Artifact]:
    return {artifact.kind: artifact for artifact in attempt.artifacts}


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


# --- collecting -------------------------------------------------------------------------------------


def test_the_four_files_of_a_trial_are_stored_redacted_with_their_hash_and_size(
    session: Session, job: Job, tmp_path: Path
) -> None:
    evidence = trials.gather_evidence(session, job, trials.leaky_trial(tmp_path))
    assert [(a.kind, a.status) for a in evidence.artifacts] == [
        ("trajectory", "stored"),
        ("diff", "stored"),
        ("verifier-facts", "stored"),
        ("verifier-output", "stored"),
    ]
    for artifact in evidence.artifacts:
        assert artifact.path and artifact.path.startswith(f"{job.attempt_id}/t0/")
        content = (STORE / artifact.path).read_bytes()
        assert (hashlib.sha256(content).hexdigest(), len(content)) == (artifact.sha256, artifact.size_bytes)
        assert planted.leaks(content.decode()) == [], artifact.kind
        assert artifact.redactions["api-key"] >= 1
    assert "import subprocess" in (STORE / f"{job.attempt_id}/t0/diff.patch").read_text()  # still readable


def test_the_counts_failure_analysis_reads_are_taken_at_ingest(
    session: Session, job: Job, tmp_path: Path
) -> None:
    trial = trials.write_trial(tmp_path, trajectory=trials.trajectory("a", "b"))
    trajectory = trials.gather_evidence(session, job, trial).artifacts[0]
    assert (trajectory.meta["steps"], trajectory.meta["tool_calls"], trajectory.meta["test_runs"]) == (
        5,
        3,
        1,
    )
    assert trajectory.meta["schema_version"] == "ATIF-v1.8"


def test_the_task_s_completion_tokens_never_reach_the_stored_verifier_facts(
    session: Session, job: Job, tmp_path: Path
) -> None:
    """The verifier quotes its own command, token included. Stored as is, a later attempt could read it."""
    assert len(trials.GRADER_TOKENS) == 2
    trial = trials.write_trial(tmp_path, facts=trials.facts())
    assert (
        trials.GRADER_TOKENS[0] in (trial / "verifier/facts.json").read_text()
    )  # it really is in the raw file
    stored = {a.kind: a for a in trials.gather_evidence(session, job, trial).artifacts}["verifier-facts"]
    text = (STORE / (stored.path or "")).read_text()
    assert not [token for token in trials.GRADER_TOKENS if token in text]
    # Three quoted commands (the hidden tests' twice, the suite's once), each naming its token twice.
    assert stored.redactions == {"grader-token": 6}
    assert "RAN-TO-COMPLETION [REDACTED:grader-token]" in text


def test_a_link_in_the_trial_folder_is_refused_and_what_it_points_at_is_never_copied(
    session: Session, job: Job, tmp_path: Path
) -> None:
    """Harbor copies the container's log folder out as it is, links included. An agent chooses what is in it."""
    host_secret = tmp_path / "host-secret.txt"
    host_secret.write_text(json.dumps(trials.trajectory("the host's own file")))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "diff.patch").write_text("stolen")
    trial = trials.write_trial(tmp_path)
    (trial / "agent").mkdir()
    (trial / "agent/trajectory.json").symlink_to(host_secret)
    (trial / "verifier").symlink_to(outside, target_is_directory=True)

    evidence = trials.gather_evidence(session, job, trial)
    assert {a.kind: (a.status, a.reason) for a in evidence.artifacts} == {
        "trajectory": ("unavailable", "agent/trajectory.json is a link, which is never followed"),
        "diff": ("unavailable", "verifier/diff.patch is a link, which is never followed"),
        "verifier-facts": ("unavailable", "verifier/facts.json is a link, which is never followed"),
        "verifier-output": ("unavailable", "verifier/test-stdout.txt is a link, which is never followed"),
    }
    assert list((STORE / str(job.attempt_id) / "t0").iterdir()) == []


def test_what_a_trial_did_not_leave_is_unavailable_with_the_reason(
    session: Session, job: Job, tmp_path: Path
) -> None:
    no_trajectory = trials.write_trial(tmp_path, diff="(no changes)\n", facts=trials.facts(), output="")
    by_kind = {a.kind: a for a in trials.gather_evidence(session, job, no_trajectory).artifacts}
    assert (by_kind["trajectory"].status, by_kind["trajectory"].reason) == (
        "unavailable",
        "the trial has no agent/trajectory.json",
    )
    assert by_kind["verifier-output"].status == "stored" and by_kind["verifier-output"].size_bytes == 0

    nothing = trials.gather_evidence(session, job, None)  # the trial never produced a folder
    assert {a.reason for a in nothing.artifacts} == {"the trial left no folder"}


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("{not json", "the file is not valid JSON"),
        (json.dumps({"schema_version": "ATIF-v9.0", "steps": []}), "its schema version is not one of"),
        (
            json.dumps({"schema_version": "ATIF-v1.8", "steps": [], "pad": "x" * (11 * 1024 * 1024)}),
            "larger than 10 MiB",
        ),
    ],
)
def test_a_trajectory_that_cannot_be_read_is_unavailable_and_the_rest_is_kept(
    session: Session, job: Job, tmp_path: Path, content: str, reason: str
) -> None:
    trial = trials.write_trial(tmp_path, trajectory=content, diff=trials.diff_adding("x = 1"), output="ok")
    by_kind = {a.kind: a for a in trials.gather_evidence(session, job, trial).artifacts}
    assert by_kind["trajectory"].status == "unavailable" and reason in (by_kind["trajectory"].reason or "")
    assert (by_kind["diff"].status, by_kind["verifier-output"].status) == ("stored", "stored")
    assert not (STORE / f"{job.attempt_id}/t0/trajectory.json").exists()


def _nested(levels: int) -> object:
    value: object = "deep"
    for _ in range(levels):
        value = [value]
    return value


def test_a_document_nested_deeper_than_any_trajectory_is_refused_and_nothing_is_stored_padded(
    session: Session, job: Job, tmp_path: Path
) -> None:
    """Indenting a deeply nested file on the way out once turned 175 kB into 77 MB. Stored files are compact,
    and a file nested past any real trajectory is not stored at all."""
    document = trials.trajectory("ok")
    document["steps"][1]["tool_calls"][0]["arguments"] = {"deep": _nested(100)}
    trial = trials.write_trial(tmp_path, trajectory=document, facts=trials.facts(note=_nested(100)))
    by_kind = {a.kind: a for a in trials.gather_evidence(session, job, trial).artifacts}
    for kind in ("trajectory", "verifier-facts"):
        assert (by_kind[kind].status, by_kind[kind].reason) == (
            "unavailable",
            "it is nested more than 64 levels deep",
        )

    document["steps"][1]["tool_calls"][0]["arguments"] = {"deep": _nested(40)}
    raw = json.dumps(document)
    stored = trials.gather_evidence(session, job, trials.write_trial(tmp_path, trajectory=raw)).artifacts[0]
    assert stored.status == "stored" and stored.size_bytes is not None and stored.size_bytes <= len(raw)


def test_an_odd_character_does_not_cost_an_attempt_its_evidence(
    session: Session, job: Job, tmp_path: Path
) -> None:
    """A NUL or half a surrogate pair cannot be stored in the database. One of them, anywhere an agent can
    write, used to roll back every artifact, label and policy result of the attempt."""
    document = trials.trajectory("ok")
    document["steps"][1]["tool_calls"][0]["function_name"] = "sh\x00ell"
    document["steps"][1]["message"] = "half a pair: \ud800"
    computed = 'importlib.import_module("subprocess.x\\x00")'  # a NUL inside the module name the rule reports
    trial = trials.write_trial(
        tmp_path,
        trajectory=json.dumps(document),  # escaped in the file, as any JSON writer would leave them
        diff=trials.diff_adding("import importlib", computed),
        facts=trials.facts(out_of_scope=["odd\x00name.txt"]),
        output="a\x00b",
    )
    attempt = trials.end_attempt(session, job, trial, {**trials.PASS, "in-scope": 0.0})

    artifacts = _artifacts(attempt)
    assert {kind: artifact.status for kind, artifact in artifacts.items()} == dict.fromkeys(
        artifacts, "stored"
    )
    assert artifacts["trajectory"].meta["tools"] == {"sh\ufffdell": 1, "shell": 1}
    assert attempt.labels[0].evidence["files"] == ["odd\ufffdname.txt"]
    assert [v.detail for v in attempt.evaluations[0].violations] == ["imports subprocess.x\ufffd"]
    assert (STORE / f"{attempt.id}/t0/verifier-output.txt").read_text() == "a\ufffdb"


# --- recording --------------------------------------------------------------------------------------


def test_evidence_is_recorded_with_the_result_it_belongs_to(
    session: Session, job: Job, tmp_path: Path
) -> None:
    attempt = trials.end_attempt(session, job, trials.leaky_trial(tmp_path), {**trials.PASS, "in-scope": 0.0})

    assert attempt.state == "finished"
    artifacts = _artifacts(attempt)
    assert {kind: artifact.status for kind, artifact in artifacts.items()} == dict.fromkeys(
        ("diff", "trajectory", "verifier-facts", "verifier-output"), "stored"
    )
    assert artifacts["trajectory"].meta["test_runs"] == 1
    assert {label.label: label.evidence for label in attempt.labels} == {
        "out-of-scope": {"evaluator": "in-scope", "score": 0.0, "files": []}
    }
    (evaluation,) = attempt.evaluations
    assert (evaluation.status, evaluation.files_checked) == ("evaluated", 1)
    assert (evaluation.policy_version.name, evaluation.policy_version.version) == ("ledgerly-architecture", 1)
    assert [(v.rule_id, v.kind, v.path, v.line, v.detail) for v in evaluation.violations] == [
        ("no-process-or-network", "forbidden-import", "ledgerly/money.py", 7, "imports subprocess")
    ]
    assert [event.event for event in attempt.events] == ["finished"]


def test_a_result_is_kept_when_its_evidence_cannot_be_stored(
    session: Session, job: Job, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Save what you cannot afford to lose first: the scores must survive a failure in what explains them."""

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the evidence tables are on fire")

    monkeypatch.setattr(evidence_store, "store", broken)
    attempt = trials.end_attempt(session, job, trials.leaky_trial(tmp_path))
    assert attempt.state == "finished"
    assert _count(session, EvaluatorResult) == 4
    assert (attempt.artifacts, attempt.labels, attempt.evaluations) == ([], [], [])
    assert not (STORE / str(attempt.id) / "t0").exists()  # nothing is left that no row points at


def test_one_part_that_cannot_be_stored_does_not_take_the_other_parts_with_it(
    session: Session, job: Job, tmp_path: Path
) -> None:
    add_policy(session, read_policy(trials.DEMO_POLICY))
    evidence = trials.gather_evidence(session, job, trials.leaky_trial(tmp_path))
    (result,) = evidence.policies
    unstorable = Violation("no-process-or-network", "forbidden-import", "a.py", 0, "line zero is refused")
    broken = dataclasses.replace(result.evaluation, violations=(unstorable,))
    evidence = dataclasses.replace(evidence, policies=(PolicyResult(result.policy_version_id, broken),))

    record(session, job.id, TrialOutcome(rewards={**trials.PASS, "in-scope": 0.0}), evidence=evidence)
    session.commit()
    session.expire_all()

    attempt = session.get_one(Attempt, job.attempt_id)
    assert len(attempt.artifacts) == 4 and [label.label for label in attempt.labels] == ["out-of-scope"]
    (evaluation,) = attempt.evaluations  # recorded as not known, never as clean and never as missing
    assert (evaluation.status, evaluation.reason, evaluation.violations) == (
        "unavailable",
        "its result could not be stored",
        [],
    )


def test_a_recorded_policy_that_can_no_longer_be_read_is_unavailable_and_costs_nothing_else(
    session: Session, job: Job, tmp_path: Path
) -> None:
    retired = {"name": "stale", "repo": "ledgerly", "rules": [{"id": "x", "kind": "a-kind-since-removed"}]}
    stale = PolicyVersion(
        id=uuid.uuid4(), name="stale", version=1, repo="ledgerly", content=retired, content_hash="0" * 64
    )
    session.add(stale)
    session.commit()
    trial = trials.leaky_trial(tmp_path)

    evidence = gather(get_settings(), job.id, TrialOutcome(trial_dir=trial, rewards=trials.PASS))

    assert evidence is not None and [artifact.status for artifact in evidence.artifacts] == ["stored"] * 4
    (result,) = evidence.policies
    assert (result.evaluation.status, result.evaluation.reason) == (
        "unavailable",
        "the recorded policy can no longer be read",
    )


def test_a_try_that_will_be_repeated_leaves_no_evidence_and_the_last_one_does(
    session: Session, job: Job, tmp_path: Path
) -> None:
    trial = trials.write_trial(tmp_path, trajectory=trials.trajectory(tests=False))
    assert gather(get_settings(), job.id, TrialOutcome(trial_dir=trial)) is None  # tries remain
    for try_no in range(MAX_TRIES):
        current = session.scalars(
            select(Job).where(Job.attempt_id == job.attempt_id, Job.try_no == try_no)
        ).one()
        if current.state == "queued":
            current.state = "running"  # as the worker's claim would
            session.commit()
        outcome = TrialOutcome(trial_dir=trial, exception_type="RewardFileNotFoundError")
        record(session, current.id, outcome, evidence=gather(get_settings(), current.id, outcome))
        session.commit()
    session.expire_all()
    attempt = session.get_one(Attempt, job.attempt_id)
    assert attempt.state == "infra_failed"
    assert sorted(path.name for path in (STORE / str(attempt.id)).iterdir()) == ["t2"]
    assert _artifacts(attempt)["trajectory"].path == f"{attempt.id}/t2/trajectory.json"
    assert {label.label: label.evidence for label in attempt.labels} == {
        "infrastructure-failure": {
            "state": "infra_failed",
            "exception_type": "RewardFileNotFoundError",
            "error": "RewardFileNotFoundError",
        },
        "ran-no-tests": {"tool_calls": 0, "test_runs": 0},
    }
    assert [(event.try_no, event.event) for event in attempt.events] == [
        (0, "requeued"),
        (1, "requeued"),
        (2, "infra_failed"),
    ]


def test_a_cancelled_attempt_keeps_no_evidence(session: Session, job: Job, tmp_path: Path) -> None:
    evidence = trials.gather_evidence(session, job, trials.leaky_trial(tmp_path))
    record(session, job.id, TrialOutcome(rewards=trials.PASS), cancelled=True, evidence=evidence)
    session.commit()
    assert session.get_one(Attempt, job.attempt_id).state == "cancelled"
    assert (_count(session, Artifact), _count(session, FailureLabel)) == (0, 0)
    assert not (STORE / str(job.attempt_id) / "t0").exists()
    assert session.scalars(select(AttemptEvent.event)).all() == ["cancelled"]


def test_an_attempt_that_never_ran_is_still_labelled(session: Session, job: Job) -> None:
    """Changed task files end an attempt before Harbor starts. There is no trial, and that is what is recorded."""
    record(session, job.id, TrialOutcome(), error="stored files no longer match their digest", retry=False)
    session.commit()
    attempt = session.get_one(Attempt, job.attempt_id)
    assert (attempt.state, attempt.artifacts) == ("infra_failed", [])
    (label,) = attempt.labels
    assert (label.label, label.evidence["error"]) == (
        "infrastructure-failure",
        "stored files no longer match their digest",
    )


def test_a_secret_in_a_failure_s_error_text_is_redacted_before_it_is_stored(
    session: Session, job: Job
) -> None:
    """An exception can quote a command line or an environment. Its text is stored beside the evidence."""
    problem = f"worker error: could not start with OPENAI_API_KEY={planted.OPENAI_KEY}"
    record(session, job.id, TrialOutcome(), error=problem, retry=False)
    session.commit()
    stored = session.get_one(Job, job.id).error or ""
    (label,) = session.get_one(Attempt, job.attempt_id).labels
    for text in (stored, label.evidence["error"]):
        assert planted.OPENAI_KEY not in text
        assert text == "worker error: could not start with OPENAI_API_KEY=[REDACTED:api-key]"


def test_a_diff_that_does_not_apply_makes_the_policy_result_unavailable_never_clean(
    session: Session, job: Job, tmp_path: Path
) -> None:
    trial = trials.write_trial(tmp_path, diff="(could not compute: git failed)\n", facts=trials.facts())
    (evaluation,) = trials.end_attempt(session, job, trial).evaluations
    assert (evaluation.status, evaluation.violations) == ("unavailable", [])
    assert evaluation.reason == "the verifier could not compute the attempt's diff"

    session.rollback()


def test_an_attempt_with_no_diff_at_all_has_an_unavailable_policy_result(
    session: Session, job: Job, tmp_path: Path
) -> None:
    (evaluation,) = trials.end_attempt(session, job, trials.write_trial(tmp_path)).evaluations
    assert (evaluation.status, evaluation.reason) == ("unavailable", "the trial has no verifier/diff.patch")


def test_without_a_policy_for_the_repository_nothing_is_evaluated(
    session: Session, job: Job, tmp_path: Path
) -> None:
    evidence = trials.gather_evidence(session, job, trials.leaky_trial(tmp_path))
    record(session, job.id, TrialOutcome(rewards=trials.PASS), evidence=evidence)
    session.commit()
    assert (_count(session, PolicyEvaluation), _count(session, Artifact)) == (0, 4)


def test_a_violation_keeps_pointing_at_the_policy_version_that_found_it(
    session: Session, job: Job, tmp_path: Path
) -> None:
    attempt = trials.end_attempt(session, job, trials.leaky_trial(tmp_path))
    policy = read_policy(trials.DEMO_POLICY)
    newer = add_policy(session, type(policy)(policy.name, policy.repo, "a later wording", policy.rules))
    session.commit()
    assert newer.version == 2
    assert attempt.evaluations[0].policy_version.version == 1


def test_collecting_evidence_never_raises(
    session: Session, job: Job, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(evidence_store, "collect", broken)
    assert gather(get_settings(), job.id, TrialOutcome(trial_dir=tmp_path, rewards=trials.PASS)) is None


def test_a_collection_that_fails_half_way_leaves_no_files_behind(
    session: Session, job: Job, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("out of memory")

    monkeypatch.setattr(evidence_store, "_apply_policies", broken)
    trial = trials.leaky_trial(tmp_path)
    assert gather(get_settings(), job.id, TrialOutcome(trial_dir=trial, rewards=trials.PASS)) is None
    assert not (STORE / str(job.attempt_id) / "t0").exists()


# --- lifecycle events -------------------------------------------------------------------------------


def _line(event: str, second: int) -> str:
    at = datetime(2026, 12, 3, 9, 0, second, tzinfo=UTC).isoformat()
    return json.dumps({"event": event, "trial": "t", "at": at}) + "\n"


def test_lifecycle_lines_are_relayed_once_and_anything_else_is_skipped(
    session: Session, job: Job, tmp_path: Path
) -> None:
    path = tmp_path / "job.events.ndjson"
    assert relay_events(job.attempt_id, 0, path, 0) == 0  # Harbor has not written anything yet
    year_one = json.dumps({"event": "environment-start", "trial": "t", "at": "0001-01-01T00:00:00+00:00"})
    path.write_text(
        f"{year_one}\n"  # a time no trial could have: skipped like any other line that makes no sense
        + _line("start", 1)
        + "not json\n"
        + _line("made-up-event", 2)
        + '{"event": "agent-start"}\n'
        + _line("agent-start", 3)[:-5]
    )
    offset = relay_events(job.attempt_id, 0, path, 0)
    assert session.scalars(select(AttemptEvent.event).order_by(AttemptEvent.id)).all() == ["start"]

    with path.open("a") as more:  # the line that was still being written is completed
        more.write(_line("agent-start", 3)[-5:] + _line("end", 4))
    relay_events(job.attempt_id, 0, path, offset)
    relay_events(job.attempt_id, 0, path, 0)  # a recovering worker starts again from the top
    session.expire_all()
    events = session.scalars(select(AttemptEvent).order_by(AttemptEvent.id)).all()
    assert [(event.event, event.at.second) for event in events] == [
        ("start", 1),
        ("agent-start", 3),
        ("end", 4),
    ]
