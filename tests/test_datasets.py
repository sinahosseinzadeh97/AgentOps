"""Freezing needs evidence: a task enters a frozen dataset only with passing validations of its current content."""

import shutil
import threading
import time
from pathlib import Path

import pytest
from conftest import DEMO_TASK, approve
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval.cli import main as aes
from agenteval.config import get_settings
from agenteval.db import get_engine, session_scope
from agenteval.models import DatasetVersion, TaskValidation, TaskVersion
from agenteval.tasks import (
    TaskError,
    create_dataset_version,
    freeze_dataset,
    import_task,
    record_validation,
    unvalidated,
    validation_status,
    verify_dataset,
)
from agenteval.validation import Validation


@pytest.fixture
def task(session: Session) -> TaskVersion:
    return import_task(session, DEMO_TASK, get_settings())


@pytest.fixture
def draft(session: Session, task: TaskVersion) -> DatasetVersion:
    return create_dataset_version(session, "demo", [task])


def _record(session: Session, task: TaskVersion, kind: str, ok: bool, digest: str | None = None) -> None:
    record_validation(session, task.task_key, Validation(kind, ok, digest or task.digest, {"stand_in": True}))


def test_a_dataset_cannot_be_frozen_before_its_tasks_are_validated(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    assert unvalidated(session, draft) == [f"{task.task_key} (check)", f"{task.task_key} (controls)"]
    with pytest.raises(TaskError, match=r"check\).*controls\)"):
        freeze_dataset(session, draft)
    assert draft.state == "draft"


def test_one_passing_checker_is_not_enough(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    _record(session, task, "check", True)
    with pytest.raises(TaskError, match=r"\(controls\)"):
        freeze_dataset(session, draft)


def test_a_failed_validation_blocks_the_freeze(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    _record(session, task, "check", True)
    _record(session, task, "controls", False)
    with pytest.raises(TaskError, match=r"\(controls\)"):
        freeze_dataset(session, draft)


def test_evidence_about_other_content_does_not_count(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    """Validations are tied to a digest: passing an earlier version of the task proves nothing about this one."""
    for kind in ("check", "controls"):
        _record(session, task, kind, True, digest="0" * 64)
    with pytest.raises(TaskError):
        freeze_dataset(session, draft)


def test_with_both_passing_on_the_current_digest_the_dataset_freezes(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    approve(session, task)
    assert unvalidated(session, draft) == []
    freeze_dataset(session, draft)
    assert draft.state == "frozen"
    assert validation_status(session, task.task_key, task.digest) == {"check": True, "controls": True}


def test_the_newest_verdict_wins_so_a_later_failure_overrides_an_earlier_pass(
    session: Session, task: TaskVersion, draft: DatasetVersion
) -> None:
    approve(session, task)
    _record(session, task, "controls", False)
    assert validation_status(session, task.task_key, task.digest) == {"check": True, "controls": False}
    with pytest.raises(TaskError):
        freeze_dataset(session, draft)


def test_the_database_itself_refuses_an_unvalidated_freeze_through_plain_sql(
    session: Session, draft: DatasetVersion
) -> None:
    """The guarantee holds below the service layer: no caller can skip it."""
    session.commit()  # the second connection must be able to see the draft
    with pytest.raises(DBAPIError, match="cannot be frozen"), session_scope() as other:
        other.execute(
            update(DatasetVersion)
            .where(DatasetVersion.id == draft.id)
            .values(state="frozen", integrity_hash="f" * 64)
        )


def test_validation_evidence_can_be_added_but_never_edited_or_deleted(
    session: Session, task: TaskVersion
) -> None:
    approve(session, task)
    session.commit()
    for statement in ("UPDATE task_validation SET ok = true", "DELETE FROM task_validation"):
        with pytest.raises(DBAPIError, match="immutable"), session_scope() as other:
            other.execute(text(statement))
    assert session.query(TaskValidation).count() == 2


def test_a_task_carries_its_own_split_and_category_into_the_dataset(
    session: Session, task: TaskVersion, draft: DatasetVersion, tmp_path: Path
) -> None:
    assert task.meta["category"] == "wrong-logic"
    assert [member.split for member in draft.members] == ["development"]
    held_out = tmp_path / DEMO_TASK.name
    shutil.copytree(DEMO_TASK, held_out)
    toml = held_out / "task.toml"
    toml.write_text(toml.read_text().replace('split = "development"', 'split = "held-out"'))
    other = create_dataset_version(session, "other", [import_task(session, held_out, get_settings())])
    assert [member.split for member in other.members] == ["held-out"]


def test_verify_all_checks_every_dataset_and_fails_when_there_is_nothing_to_verify(
    session: Session, frozen: DatasetVersion, capsys: pytest.CaptureFixture[str]
) -> None:
    assert aes(["dataset", "verify", "--all"]) == 0
    assert f"{frozen.name} v{frozen.version} verified" in capsys.readouterr().out
    session.execute(text("TRUNCATE dataset_version CASCADE"))
    session.commit()
    assert aes(["dataset", "verify", "--all"]) != 0  # verifying nothing is not a success


def test_verify_reports_a_frozen_dataset_whose_task_later_failed_validation(
    session: Session, frozen: DatasetVersion, capsys: pytest.CaptureFixture[str]
) -> None:
    task = frozen.members[0].task_version
    _record(session, task, "controls", False)
    session.commit()
    assert aes(["dataset", "verify", frozen.name]) == 1
    assert "(controls)" in capsys.readouterr().out


# --- a task being added while the dataset is being frozen ---------------------------------------------

ADD_TASK = text(
    "INSERT INTO dataset_version_task (dataset_version_id, task_version_id) VALUES (:dataset, :task)"
)
FREEZE = text(
    "UPDATE dataset_version SET state = 'frozen', integrity_hash = :hash, frozen_at = now() WHERE id = :dataset"
)
IMPATIENT = text("SET LOCAL lock_timeout = '500ms'")  # a statement that must wait fails instead of hanging


@pytest.fixture
def late(session: Session, task: TaskVersion, draft: DatasetVersion, tmp_path: Path) -> TaskVersion:
    """A second task, not yet in the draft; the first one is validated. Committed, so other connections see it."""
    copy = tmp_path / DEMO_TASK.name
    shutil.copytree(DEMO_TASK, copy)
    (copy / "instruction.md").write_text("A different request.\n")
    approve(session, task)
    other = import_task(session, copy, get_settings())
    session.commit()
    return other


def test_a_freeze_waits_for_a_task_that_is_being_added_and_then_sees_it(
    draft: DatasetVersion, late: TaskVersion
) -> None:
    """Without a lock on the version, the freeze would commit first and the task would join a frozen dataset."""
    ids = {"dataset": draft.id, "task": late.id, "hash": "f" * 64}
    with get_engine().connect() as adding, get_engine().connect() as freezing:
        adding.execute(ADD_TASK, ids)  # not committed yet
        freezing.execute(IMPATIENT)
        with pytest.raises(DBAPIError, match="lock timeout"):
            freezing.execute(FREEZE, ids)
        freezing.rollback()
        adding.commit()
        with pytest.raises(DBAPIError, match="cannot be frozen"):  # the late task has no validation
            freezing.execute(FREEZE, ids)


def test_a_task_cannot_be_added_while_a_freeze_is_committing(
    draft: DatasetVersion, late: TaskVersion
) -> None:
    ids = {"dataset": draft.id, "task": late.id, "hash": "f" * 64}
    with get_engine().connect() as freezing, get_engine().connect() as adding:
        freezing.execute(FREEZE, ids)  # not committed yet
        adding.execute(IMPATIENT)
        with pytest.raises(DBAPIError, match="lock timeout"):
            adding.execute(ADD_TASK, ids)
        adding.rollback()
        freezing.commit()
        with pytest.raises(DBAPIError, match="its tasks cannot change"):
            adding.execute(ADD_TASK, ids)


def test_a_freeze_that_raced_an_added_task_still_hashes_every_member(
    session: Session, draft: DatasetVersion, late: TaskVersion
) -> None:
    """The service computes the hash only after it holds the version, so the hash covers the late task too."""
    approve(session, late)
    session.commit()
    outcome: list[object] = []

    def freeze() -> None:
        try:
            with session_scope() as other:
                freeze_dataset(other, other.get_one(DatasetVersion, draft.id))
            outcome.append("frozen")
        except (TaskError, DBAPIError) as problem:  # the assertion below reports what went wrong
            outcome.append(problem)

    with get_engine().connect() as adding:
        adding.execute(ADD_TASK, {"dataset": draft.id, "task": late.id})
        freezing = threading.Thread(target=freeze)
        freezing.start()
        time.sleep(0.5)
        assert freezing.is_alive(), "the freeze did not wait for the uncommitted task"
        adding.commit()
        freezing.join(timeout=30)
    assert outcome == ["frozen"]
    session.expire_all()
    frozen = session.get_one(DatasetVersion, draft.id)
    assert (frozen.state, len(frozen.members)) == ("frozen", 2)
    assert verify_dataset(frozen) == []
