"""Against a real Postgres: state guards, the queue, dataset integrity, experiments and worker recovery."""

import json
import shutil
import threading
import time
from pathlib import Path

import pytest
from conftest import DEMO_TASK
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval.config import get_settings
from agenteval.db import session_scope
from agenteval.experiments import ExperimentError, cancel_experiment, create_experiment, start_experiment
from agenteval.harbor import HarborRunner, TrialOutcome
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Job, TaskVersion
from agenteval.queue import claim, enqueue
from agenteval.states import InvalidTransition, transition
from agenteval.tasks import (
    TaskError,
    create_dataset_version,
    dir_digest,
    freeze_dataset,
    import_task,
    verify_dataset,
)
from agenteval.worker import MAX_TRIES, job_name, reconcile, record, task_problem
from agenteval.worker import run as run_worker

ALL_PASS = {"fixes-the-bug": 1.0, "no-regressions": 1.0, "tests-untouched": 1.0, "in-scope": 1.0}
Agents = dict[str, AgentConfig]


def _experiment(session: Session, frozen: DatasetVersion, agents: Agents, names: tuple[str, ...] = ("oracle",),
                attempts: int = 1) -> Experiment:  # fmt: skip
    experiment = create_experiment(session, "e1", frozen.id, [agents[name].id for name in names], attempts)
    session.commit()
    return experiment


def _running_job(session: Session, experiment: Experiment) -> Job:
    """Start the experiment and bring one job to the point where Harbor would be launched."""
    start_experiment(session, experiment.id)
    job = claim(session)
    assert job is not None
    transition(session, Attempt, job.attempt_id, "running")
    session.commit()
    return job


def _count(session: Session, model: type, **where: object) -> int:
    statement = select(func.count()).select_from(model).filter_by(**where)
    return session.scalar(statement) or 0


def _modified_copy(tmp_path: Path) -> Path:
    copy = tmp_path / DEMO_TASK.name
    shutil.copytree(DEMO_TASK, copy)
    (copy / "instruction.md").write_text("A different request.\n")
    return copy


# --- states -----------------------------------------------------------------------------------------


def test_an_experiment_can_be_started_only_once(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents)
    start_experiment(session, experiment.id)
    session.commit()
    with pytest.raises(InvalidTransition):
        start_experiment(session, experiment.id)
    session.rollback()
    assert _count(session, Job) == 1


def test_a_finished_attempt_cannot_be_run_again(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    job = _running_job(session, _experiment(session, frozen, agents))
    record(session, job.id, TrialOutcome(rewards=ALL_PASS))
    session.commit()
    with pytest.raises(InvalidTransition):
        transition(session, Attempt, job.attempt_id, "running")


def test_the_database_itself_rejects_an_unknown_state(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents)
    with pytest.raises(DBAPIError), session_scope() as other:
        other.execute(text("UPDATE experiment SET state = 'bogus' WHERE id = :id"), {"id": experiment.id})


# --- queue ------------------------------------------------------------------------------------------


def test_an_attempt_is_never_queued_twice(session: Session, frozen: DatasetVersion, agents: Agents) -> None:
    attempt = _experiment(session, frozen, agents).runs[0].attempts[0]
    assert enqueue(session, attempt.id, 0) is True
    assert enqueue(session, attempt.id, 0) is False  # the same try again
    assert enqueue(session, attempt.id, 1) is False  # another try while the first is still live
    assert _count(session, Job) == 1


def test_two_claimers_never_get_the_same_job(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents, attempts=2)
    start_experiment(session, experiment.id)
    session.commit()
    first = claim(session)  # held open: not committed yet
    assert first is not None
    with session_scope() as other:
        second = claim(other)
        assert second is not None and second.id != first.id
        assert claim(other) is None


# --- datasets ---------------------------------------------------------------------------------------


def test_importing_the_same_content_twice_records_one_version(session: Session) -> None:
    first = import_task(session, DEMO_TASK, get_settings())
    assert import_task(session, DEMO_TASK, get_settings()).id == first.id
    assert _count(session, TaskVersion) == 1


def test_changed_content_is_a_new_task_version_and_a_new_dataset_version(
    session: Session, tmp_path: Path
) -> None:
    original = import_task(session, DEMO_TASK, get_settings())
    changed = import_task(session, _modified_copy(tmp_path), get_settings())
    assert changed.digest != original.digest
    assert create_dataset_version(session, "demo", [original]).version == 1
    assert create_dataset_version(session, "demo", [changed]).version == 2


def test_a_frozen_dataset_cannot_lose_or_gain_tasks(
    session: Session, frozen: DatasetVersion, tmp_path: Path
) -> None:
    extra = import_task(session, _modified_copy(tmp_path), get_settings())
    session.commit()
    with pytest.raises(DBAPIError, match="cannot change"), session_scope() as other:
        other.execute(
            text("DELETE FROM dataset_version_task WHERE dataset_version_id = :id"), {"id": frozen.id}
        )
    with pytest.raises(DBAPIError, match="cannot change"), session_scope() as other:
        other.execute(
            text("INSERT INTO dataset_version_task (dataset_version_id, task_version_id) VALUES (:d, :t)"),
            {"d": frozen.id, "t": extra.id},
        )


def test_a_frozen_dataset_cannot_be_reopened_or_rehashed(frozen: DatasetVersion) -> None:
    with pytest.raises(DBAPIError, match="cannot be changed"), session_scope() as other:
        other.execute(
            text("UPDATE dataset_version SET integrity_hash = 'forged' WHERE id = :id"), {"id": frozen.id}
        )
    with pytest.raises(DBAPIError, match="cannot be changed"), session_scope() as other:
        other.execute(
            text("UPDATE dataset_version SET state = 'draft', integrity_hash = NULL WHERE id = :id"),
            {"id": frozen.id},
        )


def test_a_task_version_can_never_be_edited(frozen: DatasetVersion) -> None:
    with pytest.raises(DBAPIError, match="immutable"), session_scope() as other:
        other.execute(text("UPDATE task_version SET path = '/elsewhere'"))


def test_freezing_twice_is_refused(session: Session, frozen: DatasetVersion) -> None:
    with pytest.raises(InvalidTransition):
        freeze_dataset(session, frozen)


def test_tampering_with_stored_files_blocks_the_experiment(session: Session, frozen: DatasetVersion,
                                                           agents: Agents) -> None:  # fmt: skip
    hidden = Path(frozen.members[0].task_version.path) / "tests/hidden/test_relai_tax_rounding.py"
    original = hidden.read_text()
    experiment = _experiment(session, frozen, agents)
    hidden.write_text(original + "\n# weakened after freezing\n")
    try:
        assert any("no longer match" in problem for problem in verify_dataset(frozen))
        with pytest.raises(ExperimentError) as refused:
            start_experiment(session, experiment.id)
        assert refused.value.code == "integrity_failed"
        session.rollback()
        assert _count(session, Job) == 0
    finally:
        hidden.write_text(original)
    assert verify_dataset(frozen) == []


# --- experiments ------------------------------------------------------------------------------------


def test_an_experiment_needs_a_frozen_dataset(session: Session, agents: Agents) -> None:
    draft = create_dataset_version(session, "demo", [import_task(session, DEMO_TASK, get_settings())])
    with pytest.raises(ExperimentError) as refused:
        create_experiment(session, "e1", draft.id, [agents["oracle"].id], 1)
    assert refused.value.code == "dataset_not_frozen"


def test_creating_an_experiment_lays_out_every_attempt_and_queues_nothing(session: Session, frozen: DatasetVersion,
                                                                          agents: Agents) -> None:  # fmt: skip
    experiment = _experiment(session, frozen, agents, names=("oracle", "nop"), attempts=3)
    assert len(experiment.runs) == 2
    assert _count(session, Attempt, state="pending") == 6
    assert _count(session, Job) == 0


def test_cancelling_stops_queued_work_and_flags_running_work(session: Session, frozen: DatasetVersion,
                                                             agents: Agents) -> None:  # fmt: skip
    experiment = _experiment(session, frozen, agents, names=("oracle", "nop"))
    running = _running_job(session, experiment)
    cancel_experiment(session, experiment.id)
    session.commit()
    session.expire_all()
    assert session.get_one(Experiment, experiment.id).state == "cancelled"
    assert _count(session, Attempt, state="cancelled") == 1
    assert _count(session, Job, state="cancelled") == 1
    flagged = session.get_one(Attempt, running.attempt_id)
    assert (flagged.state, flagged.cancel_requested) == ("running", True)

    record(
        session, running.id, TrialOutcome(rewards=ALL_PASS)
    )  # the worker reports back after stopping Harbor
    session.commit()
    session.expire_all()
    assert session.get_one(Attempt, running.attempt_id).state == "cancelled"
    assert _count(session, Job, state="cancelled") == 2


# --- recording outcomes and recovery -----------------------------------------------------------------


def test_a_graded_trial_finishes_the_attempt_and_marks_unreported_checks_missing(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents)
    job = _running_job(session, experiment)
    partial = {key: value for key, value in ALL_PASS.items() if key != "in-scope"}
    record(session, job.id, TrialOutcome(rewards=partial))
    session.commit()
    session.expire_all()
    attempt = session.get_one(Attempt, job.attempt_id)
    results = {result.evaluator_id: (result.score, result.status) for result in attempt.results}
    assert attempt.state == "finished"
    assert attempt.cost_usd is None and attempt.n_input_tokens is None
    assert results["fixes-the-bug"] == (1.0, "scored")
    assert results["in-scope"] == (None, "missing")
    assert session.get_one(Job, job.id).state == "succeeded"
    assert session.get_one(Experiment, experiment.id).state == "complete"


def test_a_trial_without_a_verdict_is_retried_then_given_up(session: Session, frozen: DatasetVersion,
                                                            agents: Agents) -> None:  # fmt: skip
    experiment = _experiment(session, frozen, agents)
    job = _running_job(session, experiment)
    for next_try in range(1, MAX_TRIES):
        record(session, job.id, TrialOutcome(exception_type="DockerError"))
        session.commit()
        session.expire_all()
        attempt = session.get_one(Attempt, job.attempt_id)
        assert (attempt.state, attempt.try_no) == ("pending", next_try)
        job = claim(session)
        assert job is not None and job.try_no == next_try
        transition(session, Attempt, job.attempt_id, "running")
        session.commit()
    record(session, job.id, TrialOutcome(exception_type="DockerError"))
    session.commit()
    session.expire_all()
    assert session.get_one(Attempt, job.attempt_id).state == "infra_failed"
    assert _count(session, Job, state="failed") == MAX_TRIES
    assert _count(session, Job, state="queued") == 0
    assert session.get_one(Experiment, experiment.id).state == "partial"


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> HarborRunner:
    monkeypatch.setattr(HarborRunner, "remove_leftovers", lambda self, name: None)  # no Docker in these tests
    return HarborRunner(get_settings())


def test_a_job_left_running_by_a_dead_worker_is_requeued_under_a_new_try(
    session: Session, frozen: DatasetVersion, agents: Agents, runner: HarborRunner
) -> None:
    job = _running_job(session, _experiment(session, frozen, agents))
    assert reconcile(runner) == 1
    session.expire_all()
    lost = session.get_one(Job, job.id)
    assert lost.state == "failed" and "worker stopped" in (lost.error or "")
    attempt = session.get_one(Attempt, job.attempt_id)
    assert (attempt.state, attempt.try_no) == ("pending", 1)
    assert session.scalars(select(Job).where(Job.state == "queued")).one().try_no == 1


def test_a_result_written_before_the_worker_died_is_kept_and_not_run_again(
    session: Session, frozen: DatasetVersion, agents: Agents, runner: HarborRunner
) -> None:
    job = _running_job(session, _experiment(session, frozen, agents))
    trial = get_settings().jobs_dir / job_name(job.attempt_id, job.try_no) / "trial-abc"
    trial.mkdir(parents=True)
    (trial / "result.json").write_text(json.dumps({"verifier_result": {"rewards": ALL_PASS}}))
    reconcile(runner)
    session.expire_all()
    assert session.get_one(Attempt, job.attempt_id).state == "finished"
    assert session.get_one(Job, job.id).state == "succeeded"
    assert _count(session, Job) == 1


def _worker_lock_held() -> bool:
    query = text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted "
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    with session_scope() as other:
        return bool(other.scalar(query))


def test_one_worker_at_a_time_and_a_stopped_worker_releases_the_lock() -> None:
    already_stopped = threading.Event()
    already_stopped.set()
    stop_first = threading.Event()
    first = threading.Thread(target=run_worker, kwargs={"stop": stop_first}, daemon=True)
    first.start()
    deadline = time.monotonic() + 10
    while not _worker_lock_held():
        assert time.monotonic() < deadline, "the first worker never took the lock"
        time.sleep(0.05)
    assert run_worker(stop=already_stopped) == 1  # refused while the first worker runs
    stop_first.set()
    first.join(timeout=10)
    assert not _worker_lock_held()  # released, not left behind on a pooled connection
    assert run_worker(stop=already_stopped) == 0


# --- found by the independent review ----------------------------------------------------------------


def test_a_failed_copy_leaves_nothing_behind_that_blocks_the_next_import(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _modified_copy(tmp_path)
    (source / "instruction.md").write_text("A request nobody imported before.\n")
    real_copytree = shutil.copytree
    depth = 0

    def interrupted(*args: object, **kwargs: object) -> object:
        """Copy everything, then fail as a full disk would. copytree calls itself for subfolders."""
        nonlocal depth
        depth += 1
        try:
            result = real_copytree(*args, **kwargs)  # type: ignore[arg-type]
        finally:
            depth -= 1
        if depth == 0:
            raise OSError("disk full")
        return result

    monkeypatch.setattr(shutil, "copytree", interrupted)
    with pytest.raises(TaskError, match="disk full"):  # a refusal with its reason, not a crash
        import_task(session, source, get_settings())
    monkeypatch.setattr(shutil, "copytree", real_copytree)
    assert import_task(session, source, get_settings()).digest == dir_digest(source)


def test_recording_an_outcome_locks_the_attempt_so_a_cancel_cannot_slip_in_between(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    job = _running_job(session, _experiment(session, frozen, agents))
    record(session, job.id, TrialOutcome(exception_type="DockerError"))  # not committed yet
    with pytest.raises(DBAPIError), session_scope() as other:
        other.execute(text("SELECT id FROM attempt WHERE id = :id FOR UPDATE NOWAIT"), {"id": job.attempt_id})
    session.commit()


def test_two_slots_finishing_at_the_same_moment_still_close_the_experiment(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents, attempts=2)
    first = _running_job(session, experiment)
    second = claim(session)
    assert second is not None
    transition(session, Attempt, second.attempt_id, "running")
    session.commit()

    record(session, first.id, TrialOutcome(rewards=ALL_PASS))  # slot one, not committed yet

    def other_slot() -> None:
        with session_scope() as other:
            record(other, second.id, TrialOutcome(rewards=ALL_PASS))

    slot_two = threading.Thread(target=other_slot)
    slot_two.start()
    time.sleep(0.5)  # give slot two time to reach the point where it would count attempts
    session.commit()
    slot_two.join(timeout=10)
    session.expire_all()
    assert session.get_one(Experiment, experiment.id).state == "complete"


def test_files_changed_after_the_experiment_started_are_caught_before_launch(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    job = _running_job(session, _experiment(session, frozen, agents))
    attempt = session.get_one(Attempt, job.attempt_id)
    assert task_problem(attempt) is None
    hidden = Path(attempt.task_version.path) / "tests/hidden/test_relai_tax_rounding.py"
    original = hidden.read_text()
    hidden.write_text(original + "\n# weakened while queued\n")
    try:
        assert "no longer match" in (task_problem(attempt) or "")
    finally:
        hidden.write_text(original)


def test_a_failure_that_cannot_succeed_on_retry_is_not_retried(
    session: Session, frozen: DatasetVersion, agents: Agents
) -> None:
    experiment = _experiment(session, frozen, agents)
    job = _running_job(session, experiment)
    record(session, job.id, TrialOutcome(), error="task files changed", retry=False)
    session.commit()
    session.expire_all()
    assert session.get_one(Attempt, job.attempt_id).state == "infra_failed"
    assert _count(session, Job, state="queued") == 0
    assert session.get_one(Experiment, experiment.id).state == "partial"


def test_a_frozen_dataset_cannot_be_deleted_or_have_a_task_moved_out(
    session: Session, frozen: DatasetVersion, tmp_path: Path
) -> None:
    draft = create_dataset_version(
        session, "scratch", [import_task(session, _modified_copy(tmp_path), get_settings())]
    )
    session.commit()
    with pytest.raises(DBAPIError, match="cannot be changed"), session_scope() as other:
        other.execute(text("DELETE FROM dataset_version WHERE id = :id"), {"id": frozen.id})
    with pytest.raises(DBAPIError, match="cannot change"), session_scope() as other:
        other.execute(
            text("UPDATE dataset_version_task SET dataset_version_id = :to WHERE dataset_version_id = :frm"),
            {"to": draft.id, "frm": frozen.id},
        )
    with pytest.raises(DBAPIError, match="cannot be changed"), session_scope() as other:
        other.execute(text("UPDATE dataset_version SET frozen_at = now() WHERE id = :id"), {"id": frozen.id})
