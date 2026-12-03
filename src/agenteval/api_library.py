"""HTTP endpoints for what experiments are made from: repositories, tasks, datasets, and the builder.

Like the rest of the API, nothing here touches Docker or runs the code of an imported repository.
Importing is git plumbing only. Building a task is git plumbing plus the benchmark's own `build.sh`,
which recreates its source repository and is trusted like the specs beside it. Validating a task
needs containers, so it is not offered here: it is run on the host with `aes tasks validate`, and
these endpoints report its recorded verdicts.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException

from agenteval.api_shared import ERROR_RESPONSES, Limit, Offset, Page, SessionDep, page
from agenteval.builder import BuildError, build_benchmark, load_spec, spec_dirs
from agenteval.config import get_settings
from agenteval.models import DatasetVersion, Repository, TaskValidation, TaskVersion
from agenteval.repos import import_repository, profile_repository
from agenteval.tasks import (
    DEFAULT_SPLIT,
    create_dataset_version,
    dir_digest,
    freeze_dataset,
    import_task,
    unvalidated,
    validation_status,
    verify_dataset,
)
from agenteval.validation import KINDS, Validation, failures

router = APIRouter(responses=ERROR_RESPONSES)
NAME = r"^[a-z0-9][a-z0-9._-]*$"


def benchmark_dir() -> Path:
    return get_settings().benchmark_dir


def _missing(what: str) -> HTTPException:
    return HTTPException(404, f"{what} does not exist")


class Evidence(BaseModel):
    name: str
    evidence: str


class Command(BaseModel):
    command: str
    evidence: str


class Commands(BaseModel):
    build: list[Command]
    lint: list[Command]
    test: list[Command]


class Language(BaseModel):
    name: str
    files: int
    bytes: int


class InstructionFile(BaseModel):
    path: str
    bytes: int


class FixCandidate(BaseModel):
    sha: str
    date: str
    subject: str
    score: int
    reasons: list[str]
    source_files: list[str]
    test_files: list[str]


class ProfileOut(BaseModel):
    """What the profiler read from one commit. Detected from files; nothing was executed."""

    commit_id: str
    profiler_version: int
    file_count: int
    languages: list[Language]
    dependency_managers: list[Evidence]
    test_frameworks: list[Evidence]
    commands: Commands
    instruction_files: list[InstructionFile]
    ci: list[str]
    fix_candidates: list[FixCandidate]


class RepositorySummary(BaseModel):
    id: uuid.UUID
    name: str
    source_kind: str
    source: str
    head_commit: str | None
    default_branch: str | None
    imported_at: datetime


class RepositoryOut(RepositorySummary):
    profile: ProfileOut | None = Field(description="Null when the repository has no commit.")


class RepositoryImport(BaseModel):
    source: str = Field(
        min_length=1, max_length=500, description="A local folder or https://github.com/owner/name."
    )
    name: str | None = Field(default=None, max_length=80, pattern=NAME)


class ValidationState(BaseModel):
    """The newest verdict of each checker on this exact content. Null: it has never run."""

    check: bool | None
    controls: bool | None


class TaskOut(BaseModel):
    id: uuid.UUID
    task_key: str
    digest: str
    category: str | None
    split: str
    repo: str | None
    primary_evaluator: str
    evaluators: list[str]
    validation: ValidationState
    created_at: datetime


class ControlOut(BaseModel):
    id: str
    expect: dict[str, float]


class ValidationOut(BaseModel):
    kind: str
    ok: bool
    created_at: datetime
    failures: list[str]
    controls_run: int | None


class TaskDetail(TaskOut):
    behavior: str
    start_commit: str | None
    fix_commit: str | None
    instruction: str
    controls: list[ControlOut]
    validations: list[ValidationOut] = Field(description="The newest run of each checker.")


class DatasetOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    state: str
    integrity_hash: str | None
    task_count: int
    splits: dict[str, int]
    frozen_at: datetime | None


class DatasetTask(BaseModel):
    split: str
    task: TaskOut


class DatasetDetail(DatasetOut):
    tasks: list[DatasetTask]
    unvalidated: list[str] = Field(
        description="Tasks without a passing validation of their content, as 'key (kind)'."
    )
    problems: list[str] = Field(description="For a frozen version: files or hash that no longer check out.")


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=NAME)
    task_version_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class SpecControl(BaseModel):
    id: str
    on: str
    expect: dict[str, float]


class SpecOut(BaseModel):
    """One hand-written spec and what has been done with it: built, recorded, validated."""

    id: str
    problem: str | None = Field(description="Why the spec cannot be read, when it cannot.")
    repo: str | None = None
    category: str | None = None
    split: str | None = None
    start_commit: str | None = None
    fix_commit: str | None = None
    hidden_tests: list[str] = []
    scope: list[str] = []
    controls: list[SpecControl] = []
    built: bool = False
    digest: str | None = None
    task_version_id: uuid.UUID | None = None
    validation: ValidationState = ValidationState(check=None, controls=None)


def _repository_out(session: Session, repository: Repository) -> RepositoryOut:
    stored = profile_repository(session, repository)
    profile = None
    if stored:
        profile = ProfileOut(
            **{key: value for key, value in stored.profile.items() if key != "profiler_version"},
            commit_id=stored.commit_id,
            profiler_version=stored.profiler_version,
            fix_candidates=stored.fix_candidates,
        )
    summary = RepositorySummary.model_validate(repository, from_attributes=True)
    return RepositoryOut(**summary.model_dump(), profile=profile)


def _task_fields(session: Session, task: TaskVersion) -> dict[str, Any]:
    return {
        "id": task.id,
        "task_key": task.task_key,
        "digest": task.digest,
        "category": task.meta.get("category"),
        "split": task.meta.get("split", DEFAULT_SPLIT),
        "repo": task.meta.get("repo"),
        "primary_evaluator": task.primary_evaluator,
        "evaluators": [evaluator["id"] for evaluator in task.evaluators],
        "validation": validation_status(session, task.task_key, task.digest),
        "created_at": task.created_at,
    }


def _task_out(session: Session, task: TaskVersion) -> TaskOut:
    return TaskOut(**_task_fields(session, task))


def _validation_out(row: TaskValidation) -> ValidationOut:
    controls = row.report.get("controls")
    return ValidationOut(
        kind=row.kind,
        ok=row.ok,
        created_at=row.created_at,
        failures=failures(Validation(row.kind, row.ok, row.digest, row.report)),
        controls_run=len(controls) if isinstance(controls, list) else None,
    )


def _task_detail(session: Session, task: TaskVersion) -> TaskDetail:
    """What is safe to show about a stored task. The reference fix and hidden tests are never read here."""
    stored = Path(task.path)
    try:
        instruction = (stored / "instruction.md").read_text()
        controls = json.loads((stored / "controls/controls.json").read_text()).get("controls", [])
    except (OSError, ValueError):
        instruction, controls = "", []
    rows = session.scalars(
        select(TaskValidation)
        .where(TaskValidation.task_key == task.task_key, TaskValidation.digest == task.digest)
        .order_by(TaskValidation.id.desc())
    ).all()
    newest = {kind: next((row for row in rows if row.kind == kind), None) for kind in KINDS}
    return TaskDetail(
        **_task_fields(session, task),
        behavior=task.meta.get("behavior", ""),
        start_commit=task.meta.get("start_commit"),
        fix_commit=task.meta.get("fix_commit"),
        instruction=instruction,
        controls=[ControlOut(id=control["id"], expect=control["expect"]) for control in controls],
        validations=[_validation_out(row) for row in newest.values() if row],
    )


def _dataset_fields(dataset: DatasetVersion) -> dict[str, Any]:
    splits: dict[str, int] = {}
    for member in dataset.members:
        splits[member.split] = splits.get(member.split, 0) + 1
    return {
        "id": dataset.id,
        "name": dataset.name,
        "version": dataset.version,
        "state": dataset.state,
        "integrity_hash": dataset.integrity_hash,
        "task_count": len(dataset.members),
        "splits": splits,
        "frozen_at": dataset.frozen_at,
    }


def _dataset_detail(session: Session, dataset: DatasetVersion) -> DatasetDetail:
    members = sorted(dataset.members, key=lambda member: (member.split, member.task_version.task_key))
    return DatasetDetail(
        **_dataset_fields(dataset),
        tasks=[DatasetTask(split=m.split, task=_task_out(session, m.task_version)) for m in members],
        unvalidated=unvalidated(session, dataset),
        problems=verify_dataset(dataset) if dataset.state == "frozen" else [],
    )


def _dataset(session: Session, dataset_id: uuid.UUID) -> DatasetVersion:
    dataset = session.get(DatasetVersion, dataset_id)
    if dataset is None:
        raise _missing(f"dataset version {dataset_id}")
    return dataset


def _spec_out(session: Session, spec_dir: Path) -> SpecOut:
    try:
        spec = load_spec(spec_dir)
    except BuildError as problem:
        return SpecOut(id=spec_dir.name, problem=str(problem))
    out = SpecOut(
        id=spec.id, problem=None, repo=spec.repo, category=spec.category, split=spec.split,
        start_commit=spec.start_commit, fix_commit=spec.fix_commit, hidden_tests=list(spec.hidden_tests),
        scope=list(spec.scope),
        controls=[SpecControl(id=c.id, on=c.base, expect=dict(c.expect)) for c in spec.controls],
    )  # fmt: skip
    task_dir = benchmark_dir() / "tasks" / spec.id
    if not (task_dir / "task.toml").is_file():
        return out
    digest = dir_digest(task_dir)
    recorded = session.scalar(
        select(TaskVersion.id).where(TaskVersion.task_key == spec.id, TaskVersion.digest == digest)
    )
    return out.model_copy(
        update={
            "built": True,
            "digest": digest,
            "task_version_id": recorded,
            "validation": ValidationState(**validation_status(session, spec.id, digest)),
        }
    )


@router.get("/repositories", tags=["repositories"])
def list_repositories(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[RepositorySummary]:
    statement = select(Repository).order_by(Repository.name)
    return page(
        session, statement, limit, offset, lambda r: RepositorySummary.model_validate(r, from_attributes=True)
    )


@router.post("/repositories", status_code=201, tags=["repositories"])
def post_repository(body: RepositoryImport, session: SessionDep) -> RepositoryOut:
    """Mirror a repository into the store, read-only, and profile it. None of its code runs."""
    repository = import_repository(session, body.source, body.name, get_settings())
    return _repository_out(session, repository)


@router.get("/repositories/{repository_id}", tags=["repositories"])
def read_repository(repository_id: uuid.UUID, session: SessionDep) -> RepositoryOut:
    repository = session.get(Repository, repository_id)
    if repository is None:
        raise _missing(f"repository {repository_id}")
    return _repository_out(session, repository)


@router.get("/tasks", tags=["tasks"])
def list_tasks(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[TaskOut]:
    """Every recorded task version, newest first, with the verdicts recorded for its content."""
    statement = select(TaskVersion).order_by(TaskVersion.created_at.desc(), TaskVersion.task_key)
    return page(session, statement, limit, offset, lambda task: _task_out(session, task))


@router.get("/tasks/{task_version_id}", tags=["tasks"])
def read_task_version(task_version_id: uuid.UUID, session: SessionDep) -> TaskDetail:
    task = session.get(TaskVersion, task_version_id)
    if task is None:
        raise _missing(f"task version {task_version_id}")
    return _task_detail(session, task)


@router.get("/datasets", tags=["datasets"])
def list_datasets(session: SessionDep, limit: Limit = 50, offset: Offset = 0) -> Page[DatasetOut]:
    statement = (
        select(DatasetVersion)
        .options(selectinload(DatasetVersion.members))
        .order_by(DatasetVersion.name, DatasetVersion.version.desc())
    )
    return page(session, statement, limit, offset, lambda d: DatasetOut(**_dataset_fields(d)))


@router.post("/datasets", status_code=201, tags=["datasets"])
def post_dataset(body: DatasetCreate, session: SessionDep) -> DatasetDetail:
    """A new draft version of the named dataset. Each task keeps the split it declares."""
    wanted = list(dict.fromkeys(body.task_version_ids))
    tasks = session.scalars(select(TaskVersion).where(TaskVersion.id.in_(wanted))).all()
    if len(tasks) != len(wanted):
        raise _missing("one of the task versions")
    return _dataset_detail(session, create_dataset_version(session, body.name, list(tasks)))


@router.get("/datasets/{dataset_id}", tags=["datasets"])
def read_dataset(dataset_id: uuid.UUID, session: SessionDep) -> DatasetDetail:
    return _dataset_detail(session, _dataset(session, dataset_id))


@router.post("/datasets/{dataset_id}/freeze", tags=["datasets"])
def post_freeze(dataset_id: uuid.UUID, session: SessionDep) -> DatasetDetail:
    """Freeze a draft. Refused unless every task has passing validations of its current content."""
    dataset = _dataset(session, dataset_id)
    freeze_dataset(session, dataset)
    return _dataset_detail(session, dataset)


@router.get("/builder/specs", tags=["builder"])
def list_specs(session: SessionDep) -> list[SpecOut]:
    """The benchmark's specs, with whether each is built, recorded and validated."""
    found = sorted(path.parent for path in (benchmark_dir() / "specs").glob("*/spec.toml"))
    return [_spec_out(session, spec_dir) for spec_dir in found]


@router.post("/builder/specs/{spec_id}/build", tags=["builder"])
def post_build(spec_id: str, session: SessionDep) -> SpecOut:
    """Generate the task from its spec and record it. It still has to be validated on the host."""
    try:
        spec_dir = spec_dirs(benchmark_dir(), [spec_id])[0]
    except BuildError as unknown:
        raise _missing(f"spec {spec_id}") from unknown
    report = build_benchmark(benchmark_dir(), [spec_id])[0]
    import_task(session, report.path, get_settings())
    return _spec_out(session, spec_dir)
