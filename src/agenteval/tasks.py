"""The task store and dataset versions: import, validate, freeze, verify.

An imported task is copied into the store under its content digest and never edited
there. A dataset version lists task versions; freezing it needs a passing validation of
every task's current content and records one hash over the list, and every experiment
re-checks both the files and the hash before it starts.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from agenteval.config import Settings
from agenteval.models import DatasetVersion, DatasetVersionTask, TaskValidation, TaskVersion
from agenteval.states import transition

if TYPE_CHECKING:
    from agenteval.validation import Validation

# The same folders upstream's dir_digest skips, so our digests equal the ones its checkers record.
JUNK_DIRS = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        ".nox",
        "node_modules",
        ".venv",
        "venv",
        ".git",
        ".hg",
        ".svn",
    }
)
COMPOSE_FILES = ("docker-compose.yaml", "docker-compose.yml", "compose.yaml", "compose.yml")
DEFAULT_SPLIT = "development"
VALIDATION_KINDS = ("check", "controls")
META_KEYS = (
    "category",
    "kind",
    "repo",
    "start_commit",
    "fix_commit",
    "fix_date",
)  # from [metadata.relai.coding]


class TaskError(ValueError):
    """The task or dataset cannot be accepted, with the reason. `code` is stable for programs."""

    def __init__(self, message: str, code: str = "task_refused") -> None:
        super().__init__(message)
        self.code = code


def _files(root: Path) -> list[Path]:
    found = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in JUNK_DIRS)
        found.extend(Path(current) / name for name in sorted(names))
    return found


def dir_digest(root: Path) -> str:
    """sha256 over relative paths and file bytes, as upstream computes it (top-level README.md excluded)."""
    digest = hashlib.sha256()
    for path in _files(root):
        relative = path.relative_to(root).as_posix()
        if relative == "README.md":
            continue
        digest.update(relative.encode() + b"\0")
        digest.update(os.readlink(path).encode() if path.is_symlink() else path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _is_root(user: object) -> bool:
    """Root however it is spelled: empty, `root`, uid 0, with or without a `:group` part."""
    name = str(user).split(":", 1)[0].strip()
    return name in ("", "root") or (name.isdigit() and int(name) == 0)


def _has_symlink(root: Path) -> bool:
    """Any symlink at all. os.walk lists a link to a directory among directories and never enters it."""
    return any(
        os.path.islink(os.path.join(current, name))
        for current, dirs, names in os.walk(root)
        for name in (*dirs, *names)
    )


def read_task(task_dir: Path) -> tuple[str, list[dict[str, Any]], str]:
    """Return (task key, code evaluators, primary evaluator), refusing tasks that break the isolation rules."""
    try:
        config = tomllib.loads((task_dir / "task.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise TaskError(f"{task_dir.name}: task.toml cannot be read: {error}") from error
    relai = config.get("metadata", {}).get("relai", {})
    key = relai.get("id")
    if key != task_dir.name:
        raise TaskError(f"{task_dir.name}: [metadata.relai].id must equal the folder name")
    if _is_root(config.get("agent", {}).get("user", "")):
        raise TaskError(f"{key}: [agent].user must be a non-root user")
    if any((task_dir / "environment" / name).exists() for name in COMPOSE_FILES):
        raise TaskError(
            f"{key}: tasks that ship their own compose file are refused (it could add mounts or privileges)"
        )
    if _has_symlink(task_dir):
        raise TaskError(f"{key}: tasks may not contain symlinks")
    declared = relai.get("evaluators", [])
    if not isinstance(declared, list) or any(
        not isinstance(e, dict) or not isinstance(e.get("id"), str) for e in declared
    ):
        raise TaskError(f"{key}: every evaluator needs an id")
    evaluators = [
        {"id": e["id"], "min_score": e.get("min_score", 0.0), "max_score": e.get("max_score", 1.0)}
        for e in declared
        if e.get("type") == "code"
    ]
    primary = relai.get("coding", {}).get("primary")
    if primary not in {e["id"] for e in evaluators}:
        raise TaskError(f"{key}: [metadata.relai.coding].primary must name a code evaluator")
    return key, evaluators, primary


def read_meta(task_dir: Path) -> dict[str, Any]:
    """What a task says about itself, for listing and for its split. Call after `read_task` accepted it."""
    relai = tomllib.loads((task_dir / "task.toml").read_text()).get("metadata", {}).get("relai", {})
    coding = relai.get("coding", {})
    meta = {key: coding[key] for key in META_KEYS if isinstance(coding.get(key), str)}
    return {**meta, "split": relai.get("split", DEFAULT_SPLIT), "behavior": str(relai.get("behavior", ""))}


def _copy_into_store(source: Path, stored: Path, digest: str, key: str) -> None:
    """Copy to a staging folder, verify it, then rename. A failed copy leaves nothing at the final path."""
    stored.parent.mkdir(parents=True, exist_ok=True)
    staging = stored.parent / f".staging-{uuid.uuid4().hex}"
    try:
        shutil.copytree(source, staging, symlinks=True, ignore=shutil.ignore_patterns(*JUNK_DIRS))
        if dir_digest(staging) != digest:
            raise TaskError(f"{key}: the task changed while it was being imported")
        staging.rename(stored)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def import_task(session: Session, task_dir: Path, settings: Settings) -> TaskVersion:
    """Copy a task into the store under its digest and record it. Importing the same content twice is a no-op."""
    key, evaluators, primary = read_task(task_dir)
    digest = dir_digest(task_dir)
    existing = session.scalar(
        select(TaskVersion).where(TaskVersion.task_key == key, TaskVersion.digest == digest)
    )
    if existing:
        return existing
    stored = settings.task_store / key / digest[:16] / key
    if not stored.exists():
        try:
            _copy_into_store(task_dir, stored, digest, key)
        except OSError as problem:
            raise TaskError(f"{key}: the task could not be copied into the store: {problem}") from problem
    elif dir_digest(stored) != digest:
        raise TaskError(f"{key}: the stored copy no longer matches its digest; the task store was changed")
    version = TaskVersion(
        task_key=key,
        digest=digest,
        path=str(stored),
        evaluators=evaluators,
        primary_evaluator=primary,
        meta=read_meta(task_dir),
    )
    session.add(version)
    session.flush()
    return version


def record_validation(session: Session, task_key: str, result: Validation) -> TaskValidation:
    """Append one checker's verdict. Evidence is never edited: a new run adds a new row."""
    row = TaskValidation(
        task_key=task_key, digest=result.digest, kind=result.kind, ok=result.ok, report=result.report
    )
    session.add(row)
    session.flush()
    return row


def validation_status(session: Session, task_key: str, digest: str) -> dict[str, bool | None]:
    """The newest verdict of each checker on this content; None where it has never run."""
    oldest_first = (
        select(TaskValidation.kind, TaskValidation.ok)
        .where(TaskValidation.task_key == task_key, TaskValidation.digest == digest)
        .order_by(TaskValidation.id)
    )
    verdicts: dict[str, bool | None] = dict.fromkeys(VALIDATION_KINDS)
    for kind, ok in session.execute(oldest_first):  # a later row replaces an earlier one
        verdicts[kind] = ok
    return verdicts


def unvalidated(session: Session, dataset: DatasetVersion) -> list[str]:
    """Tasks lacking a passing validation of their current content, as "key (kind)".

    The rule lives in the database (migration 0002), where the freeze trigger applies it too.
    """
    session.flush()
    return list(session.scalars(text("SELECT unvalidated_tasks(:id)"), {"id": dataset.id}))


def create_dataset_version(
    session: Session, name: str, task_versions: list[TaskVersion], split: str | None = None
) -> DatasetVersion:
    """A new draft version of the named dataset. Changing a frozen dataset always means a new version.

    Each task keeps the split it declares (development or held-out) unless `split` overrides it.
    """
    latest = session.scalar(select(func.max(DatasetVersion.version)).where(DatasetVersion.name == name)) or 0
    dataset = DatasetVersion(id=uuid.uuid4(), name=name, version=latest + 1)
    dataset.members = [
        DatasetVersionTask(task_version_id=tv.id, split=split or tv.meta.get("split", DEFAULT_SPLIT))
        for tv in task_versions
    ]
    session.add(dataset)
    session.flush()
    return dataset


def integrity_hash(dataset: DatasetVersion) -> str:
    lines = sorted(f"{m.task_version.task_key}\0{m.task_version.digest}\0{m.split}" for m in dataset.members)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def freeze_dataset(session: Session, dataset: DatasetVersion) -> str:
    # Hold the version first: a task being added in another transaction either commits before this
    # line returns, and is then validated and hashed below, or waits and is refused (migration 0003).
    session.execute(select(DatasetVersion.id).where(DatasetVersion.id == dataset.id).with_for_update())
    session.refresh(dataset, ["members"])
    if not dataset.members:
        raise TaskError(f"{dataset.name} v{dataset.version} has no tasks")
    missing = unvalidated(session, dataset)
    if missing:
        raise TaskError(
            f"{dataset.name} v{dataset.version} cannot be frozen: no passing validation of the current "
            f"content of {', '.join(missing)}",
            code="not_validated",
        )
    digest = integrity_hash(dataset)
    try:
        transition(
            session, DatasetVersion, dataset.id, "frozen", integrity_hash=digest, frozen_at=datetime.now(UTC)
        )
    except DBAPIError as refused:
        # The database applies the same rule (migration 0002). It can still say no here when a failing
        # verdict was recorded between the check above and this update.
        if "cannot be frozen" not in str(refused.orig):
            raise
        raise TaskError(str(refused.orig).splitlines()[0], code="not_validated") from refused
    session.refresh(dataset)
    return digest


def verify_dataset(dataset: DatasetVersion) -> list[str]:
    """Problems that make a frozen dataset untrustworthy; empty when files and hash both check out."""
    problems = []
    if dataset.state != "frozen":
        problems.append(f"{dataset.name} v{dataset.version} is {dataset.state}, not frozen")
    for member in dataset.members:
        task = member.task_version
        if not Path(task.path).is_dir():
            problems.append(f"{task.task_key}: stored files are missing")
        elif dir_digest(Path(task.path)) != task.digest:
            problems.append(f"{task.task_key}: stored files no longer match their recorded digest")
    if dataset.integrity_hash != integrity_hash(dataset):
        problems.append("the dataset's task list no longer matches its integrity hash")
    return problems
