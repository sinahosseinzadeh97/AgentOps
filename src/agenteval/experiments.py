"""Experiments: create, start, cancel, and the roll-up of their state."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Job, Run
from agenteval.queue import enqueue, live_jobs
from agenteval.states import transition, transition_where, try_transition
from agenteval.tasks import verify_dataset

MAX_LIVE_JOBS = 500  # backpressure: starting an experiment is refused beyond this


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


def create_experiment(
    session: Session,
    name: str,
    dataset_version_id: uuid.UUID,
    agent_config_ids: list[uuid.UUID],
    attempts_per_task: int,
) -> Experiment:
    """A draft experiment: every agent runs every task of the frozen dataset `attempts_per_task` times."""
    dataset = session.get(DatasetVersion, dataset_version_id)
    if dataset is None:
        raise ExperimentError("not_found", f"dataset version {dataset_version_id} does not exist")
    if dataset.state != "frozen":
        raise ExperimentError(
            "dataset_not_frozen", f"{dataset.name} v{dataset.version} is {dataset.state}, not frozen"
        )
    wanted = set(agent_config_ids)
    agents = session.scalars(
        select(AgentConfig).where(AgentConfig.id.in_(wanted)).order_by(AgentConfig.name)
    ).all()
    if not wanted or len(agents) != len(wanted):
        raise ExperimentError(
            "unknown_agent", "every agent configuration must exist, and at least one is needed"
        )
    if session.scalar(select(Experiment.id).where(Experiment.name == name)):
        raise ExperimentError("name_taken", f"an experiment named {name!r} already exists")
    experiment = Experiment(name=name, dataset_version_id=dataset.id, attempts_per_task=attempts_per_task)
    for agent in agents:
        run = Run(agent_config_id=agent.id)
        run.attempts = [
            Attempt(task_version_id=member.task_version_id, attempt_no=number)
            for member in dataset.members
            for number in range(1, attempts_per_task + 1)
        ]
        experiment.runs.append(run)
    session.add(experiment)
    session.flush()
    return experiment


def start_experiment(session: Session, experiment_id: uuid.UUID) -> Experiment:
    """Re-verify the frozen dataset, then queue every attempt. Starting twice is refused by the state check."""
    experiment = get_experiment(session, experiment_id)
    problems = verify_dataset(experiment.dataset_version)
    if problems:
        raise ExperimentError("integrity_failed", "; ".join(problems))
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
