"""Lifecycle states. Every change goes through `transition`, a compare-and-set UPDATE.

The UPDATE names the states a row may come from, so two actors racing for the same
row cannot both win: the loser changes zero rows and gets InvalidTransition.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from agenteval.models import Attempt, Base, DatasetVersion, Experiment, Job, OptimizationCandidate

# table -> target state -> states it may be entered from
ALLOWED: dict[str, dict[str, frozenset[str]]] = {
    "dataset_version": {
        "frozen": frozenset({"draft"}),
        "retired": frozenset({"frozen"}),
    },
    "experiment": {
        "running": frozenset({"draft"}),
        "complete": frozenset({"running"}),
        "partial": frozenset({"running"}),
        "cancelled": frozenset({"draft", "running"}),
    },
    "attempt": {
        "running": frozenset({"pending"}),
        "pending": frozenset({"running"}),  # a retry after an infrastructure failure or a lost worker
        "finished": frozenset({"running"}),
        "infra_failed": frozenset({"running", "pending"}),  # pending: it could never be started
        "cancelled": frozenset({"pending", "running"}),
    },
    "job": {
        "running": frozenset({"queued"}),
        "succeeded": frozenset({"running"}),
        "failed": frozenset({"running"}),
        "cancelled": frozenset({"queued", "running"}),
    },
    # The database refuses any other move as well (migration 0004), and a baseline is never rolled back.
    "optimization_candidate": {
        "approved": frozenset({"proposed"}),  # by a person; nothing is spent before this
        "evaluating": frozenset({"approved"}),  # its development trials are queued
        "accepted": frozenset({"evaluating"}),  # by the gate
        "rejected": frozenset({"proposed", "approved", "evaluating"}),  # by a person, or by the gate
        "inconclusive": frozenset({"evaluating"}),  # the gate could not decide on what was recorded
        "rolled_back": frozenset({"accepted"}),  # an earlier champion was restored
    },
}

Stateful = type[DatasetVersion] | type[Experiment] | type[Attempt] | type[Job] | type[OptimizationCandidate]


class InvalidTransition(Exception):
    """The row was not in a state the transition may start from."""


def try_transition(session: Session, model: Stateful, row_id: uuid.UUID, to: str, **values: Any) -> bool:
    """Move a row to `to` if it is in an allowed state. Returns whether it moved."""
    allowed = ALLOWED[model.__tablename__][to]
    statement = update(model).where(model.id == row_id, model.state.in_(allowed)).values(state=to, **values)
    return session.execute(statement).rowcount == 1


def transition(session: Session, model: Stateful, row_id: uuid.UUID, to: str, **values: Any) -> None:
    if not try_transition(session, model, row_id, to, **values):
        raise InvalidTransition(f"{model.__tablename__} {row_id} cannot move to {to!r}")


def transition_where(session: Session, model: Stateful, condition: Any, to: str, **values: Any) -> int:
    """Move every row matching `condition` that is in an allowed state. Returns how many moved."""
    allowed = ALLOWED[model.__tablename__][to]
    statement = update(model).where(condition, model.state.in_(allowed)).values(state=to, **values)
    return session.execute(statement).rowcount


__all__ = ["ALLOWED", "Base", "InvalidTransition", "transition", "transition_where", "try_transition"]
