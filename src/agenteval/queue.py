"""The job queue: a Postgres table.

Enqueueing is idempotent (unique key per attempt try, and at most one live job per
attempt). Claiming uses FOR UPDATE SKIP LOCKED, so concurrent claimers never get the
same job and never wait on each other.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from agenteval.models import Job
from agenteval.states import transition

LIVE_STATES = ("queued", "running")


def enqueue(session: Session, attempt_id: uuid.UUID, try_no: int) -> bool:
    """Queue one try of an attempt. Returns False when that try, or another live job, already exists."""
    statement = (
        insert(Job)
        .values(
            id=uuid.uuid4(),
            attempt_id=attempt_id,
            try_no=try_no,
            idempotency_key=f"execute:{attempt_id}:{try_no}",
        )
        .on_conflict_do_nothing()
        .returning(Job.id)
    )
    return session.execute(statement).first() is not None


def claim(session: Session) -> Job | None:
    """Take the oldest queued job and mark it running, or return None when the queue is empty."""
    job = session.scalars(
        select(Job)
        .where(Job.state == "queued")
        .order_by(Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).first()
    if job is None:
        return None
    transition(session, Job, job.id, "running", claimed_at=func.now())
    return job


def live_jobs(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Job).where(Job.state.in_(LIVE_STATES))) or 0
