"""What every group of endpoints shares: the session, pagination and the one error shape."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from agenteval.db import session_scope


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


# scope="function": the transaction commits before the response is sent, so a client that reads
# straight after a write sees it, and a failed commit becomes an error response rather than a lie.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable, for programs.")
    message: str = Field(description="For people.")


class ErrorResponse(BaseModel):
    """Every refusal, whatever its cause, has this shape."""

    error: ErrorDetail


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorResponse} for status in (404, 409, 422)
}


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


def page[Row, Out](session: Session, statement: Select[Any], limit: int, offset: int,
                    convert: Callable[[Row], Out]) -> Page[Out]:  # fmt: skip
    total = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    rows = session.scalars(statement.limit(limit).offset(offset)).all()
    return Page(items=[convert(row) for row in rows], total=total, limit=limit, offset=offset)
