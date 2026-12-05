"""Experiments: create, start, cancel, and the roll-up of their state."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from agenteval.agents import takes_instructions
from agenteval.models import (
    AgentConfig,
    Attempt,
    DatasetVersion,
    DatasetVersionTask,
    Experiment,
    InstructionBundle,
    Job,
    Run,
    TaskVersion,
)
from agenteval.queue import enqueue, live_jobs
from agenteval.states import transition, transition_where, try_transition
from agenteval.tasks import verify_dataset

MAX_LIVE_JOBS = 500  # backpressure: starting an experiment is refused beyond this
DEVELOPMENT, HELD_OUT = "development", "held-out"
SPLITS = (DEVELOPMENT, HELD_OUT)
RESERVED_PREFIX = "opt."  # experiments the optimization loop names itself: opt.<session>.c<n>.dev


class ExperimentError(ValueError):
    """A request the domain refuses. `code` is stable; `message` is for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> datetime:
    return datetime.now(UTC)


def get_experiment(session: Session, experiment_id: uuid.UUID) -> Experiment:
    experiment = session.get(Experiment, experiment_id)
    if experiment is None:
        raise ExperimentError("not_found", f"experiment {experiment_id} does not exist")
    return experiment


def lay_out(
    session: Session,
    name: str,
    dataset: DatasetVersion,
    agents: Sequence[AgentConfig],
    attempts_per_task: int,
    split: str | None = None,
    bundle: InstructionBundle | None = None,
) -> Experiment:
    """The rows of a draft experiment: a run per agent, an attempt per task of the split and repetition.

    It does not ask whether a bundle may run on this split. `create_experiment` does, and the database
    does again when the transaction commits (migration 0004).
    """
    members = [member for member in dataset.members if split is None or member.split == split]
    if not members:
        raise ExperimentError("empty_split", f"{dataset.name} v{dataset.version} has no {split} task")
    if bundle is not None:
        for agent in agents:
            if not takes_instructions(agent):
                raise ExperimentError(
                    "agent_takes_no_instructions",
                    f"{agent.name} reads no instruction file, so a run of it cannot carry a bundle",
                )
        if split == DEVELOPMENT:
            _refuse_held_out_elsewhere(session, dataset, members)
    if session.scalar(select(Experiment.id).where(Experiment.name == name)):
        raise ExperimentError("name_taken", f"an experiment named {name!r} already exists")
    experiment = Experiment(
        name=name, dataset_version_id=dataset.id, attempts_per_task=attempts_per_task, split=split
    )
    for agent in agents:
        run = Run(agent_config_id=agent.id, instruction_bundle_id=bundle.id if bundle else None)
        run.attempts = [
            Attempt(task_version_id=member.task_version_id, attempt_no=number)
            for member in members
            for number in range(1, attempts_per_task + 1)
        ]
        experiment.runs.append(run)
    session.add(experiment)
    session.flush()
    return experiment


def _refuse_held_out_elsewhere(
    session: Session, dataset: DatasetVersion, members: Sequence[DatasetVersionTask]
) -> None:
    """A task that another frozen dataset version holds out is not a development task for a bundle.

    The split is a label on (dataset version, task). Without this, listing the same tasks as development
    in a new version would open them to every candidate, and no look would be counted.
    """
    keys = {member.task_version.task_key for member in members}
    found = session.execute(
        select(TaskVersion.task_key, DatasetVersion.name, DatasetVersion.version)
        .join(DatasetVersionTask, DatasetVersionTask.task_version_id == TaskVersion.id)
        .join(DatasetVersion, DatasetVersion.id == DatasetVersionTask.dataset_version_id)
        .where(
            DatasetVersionTask.split == HELD_OUT,
            DatasetVersion.state == "frozen",
            DatasetVersion.id != dataset.id,
            TaskVersion.task_key.in_(keys),
        )
        .order_by(TaskVersion.task_key, DatasetVersion.name, DatasetVersion.version)
    ).first()
    if found:
        task, name, version = found
        raise ExperimentError(
            "held_out_elsewhere",
            f"{task} is a held-out task of {name} v{version}: a run that carries an instruction bundle "
            "cannot use it as a development task",
        )


def create_experiment(
    session: Session,
    name: str,
    dataset_version_id: uuid.UUID,
    agent_config_ids: list[uuid.UUID],
    attempts_per_task: int,
    *,
    split: str | None = None,
    bundle_id: uuid.UUID | None = None,
) -> Experiment:
    """A draft experiment: every agent runs every task of the frozen dataset `attempts_per_task` times.

    `split` keeps it to the tasks of one split. `bundle_id` gives every run that instruction bundle, and
    then the split must be development: held-out tasks are sealed, and run with a bundle only as the one
    evaluation of a candidate the gate accepted (optimization.py).
    """
    dataset = session.get(DatasetVersion, dataset_version_id)
    if dataset is None:
        raise ExperimentError("not_found", f"dataset version {dataset_version_id} does not exist")
    if dataset.state != "frozen":
        raise ExperimentError(
            "dataset_not_frozen", f"{dataset.name} v{dataset.version} is {dataset.state}, not frozen"
        )
    if split is not None and split not in SPLITS:
        raise ExperimentError("unknown_split", f"{split!r} is not one of {', '.join(SPLITS)}")
    if name.startswith(RESERVED_PREFIX):
        raise ExperimentError(
            "name_reserved", f"names starting with {RESERVED_PREFIX!r} belong to the optimization loop"
        )
    wanted = set(agent_config_ids)
    agents = session.scalars(
        select(AgentConfig).where(AgentConfig.id.in_(wanted)).order_by(AgentConfig.name)
    ).all()
    if not wanted or len(agents) != len(wanted):
        raise ExperimentError(
            "unknown_agent", "every agent configuration must exist, and at least one is needed"
        )
    bundle = None
    if bundle_id is not None:
        bundle = session.get(InstructionBundle, bundle_id)
        if bundle is None:
            raise ExperimentError("not_found", f"instruction bundle {bundle_id} does not exist")
        if split != DEVELOPMENT:
            raise ExperimentError(
                "holdout_sealed",
                "a run that carries an instruction bundle runs on the development split only: held-out "
                "tasks run once, for a candidate the gate accepted",
            )
    return lay_out(session, name, dataset, agents, attempts_per_task, split, bundle)


def start_experiment(session: Session, experiment_id: uuid.UUID) -> Experiment:
    """Re-verify the frozen dataset, then queue every attempt. Starting twice is refused by the state check."""
    experiment = get_experiment(session, experiment_id)
    problems = verify_dataset(experiment.dataset_version)
    if problems:
        raise ExperimentError("integrity_failed", "; ".join(problems))
    from agenteval.consent import clear_agent  # here, not at the top: consent raises this module's error

    for run in experiment.runs:  # before anything is queued: consent to the data flow, approval to spend
        clear_agent(session, run.agent_config)
    attempts = [attempt for run in experiment.runs for attempt in run.attempts]
    if live_jobs(session) + len(attempts) > MAX_LIVE_JOBS:
        raise ExperimentError("queue_full", f"the queue cannot take {len(attempts)} more jobs right now")
    transition(session, Experiment, experiment.id, "running", started_at=_now())
    for attempt in attempts:
        enqueue(session, attempt.id, attempt.try_no)
    session.refresh(experiment)
    return experiment


def cancel_experiment(session: Session, experiment_id: uuid.UUID) -> Experiment:
    """Cancel what has not started, and ask the worker to stop what is running."""
    experiment = get_experiment(session, experiment_id)
    now = _now()
    transition(session, Experiment, experiment.id, "cancelled", finished_at=now)
    attempts = select(Attempt.id).join(Run).where(Run.experiment_id == experiment.id)
    transition_where(
        session,
        Attempt,
        Attempt.id.in_(attempts) & (Attempt.state == "pending"),
        "cancelled",
        finished_at=now,
    )
    session.execute(
        update(Attempt)
        .where(Attempt.id.in_(attempts), Attempt.state == "running")
        .values(cancel_requested=True)
    )
    transition_where(
        session, Job, Job.attempt_id.in_(attempts) & (Job.state == "queued"), "cancelled", finished_at=now
    )
    session.refresh(experiment)
    return experiment


def roll_up(session: Session, experiment_id: uuid.UUID) -> None:
    """Close a running experiment once no attempt is pending or running. Idempotent.

    The caller must hold the experiment's row lock (the worker's `record` does), or two slots
    finishing together could each miss the other's attempt and leave the experiment running.
    """
    counts = dict(
        session.execute(
            select(Attempt.state, func.count())
            .join(Run)
            .where(Run.experiment_id == experiment_id)
            .group_by(Attempt.state)
        ).all()
    )
    if counts.get("pending") or counts.get("running"):
        return
    outcome = "complete" if set(counts) <= {"finished"} else "partial"
    try_transition(session, Experiment, experiment_id, outcome, finished_at=_now())
