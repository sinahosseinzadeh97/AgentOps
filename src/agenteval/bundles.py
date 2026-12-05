"""Instruction bundles: the instruction file an agent run is given, kept as data.

The text is untrusted, whoever supplied it. Here it is bounded, hashed and stored, byte for byte. Nothing
on the host parses it, formats it or runs it: it travels to the trial as a file (see `worker.write_instructions`).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval.experiments import ExperimentError
from agenteval.models import InstructionBundle

MAX_BYTES = 64 * 1024  # the database refuses more as well
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,79}")


def _refuse(message: str) -> ExperimentError:
    return ExperimentError("bundle_refused", message)


def encode(content: str) -> bytes:
    """The bytes that are stored and hashed, or a refusal. One pass over the text, whatever it holds."""
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise _refuse("an instruction file must be valid UTF-8 text") from None
    if not data:
        raise _refuse("an instruction file cannot be empty")
    if len(data) > MAX_BYTES:
        raise _refuse(f"an instruction file may hold at most {MAX_BYTES} bytes, not {len(data)}")
    if b"\x00" in data:
        raise _refuse("an instruction file cannot hold a NUL character")
    return data


def add_bundle(session: Session, name: str, content: str) -> InstructionBundle:
    """Record an instruction file. Content equal to the newest version is that version; else the next one."""
    if not _NAME.fullmatch(name):
        raise _refuse(
            "a bundle name is 1 to 80 of a-z, 0-9, dot, dash and underscore, starting with a letter or digit"
        )
    data = encode(content)
    digest = hashlib.sha256(data).hexdigest()
    newest = session.scalars(
        select(InstructionBundle)
        .where(InstructionBundle.name == name)
        .order_by(InstructionBundle.version.desc())
        .limit(1)
    ).first()
    if newest and newest.sha256 == digest:
        return newest
    bundle = InstructionBundle(
        id=uuid.uuid4(), name=name, version=(newest.version if newest else 0) + 1, content=content,
        sha256=digest, size_bytes=len(data),
    )  # fmt: skip
    session.add(bundle)
    session.flush()
    return bundle


def get_bundle(session: Session, bundle_id: uuid.UUID) -> InstructionBundle:
    bundle = session.get(InstructionBundle, bundle_id)
    if bundle is None:
        raise ExperimentError("not_found", f"instruction bundle {bundle_id} does not exist")
    return bundle


def read_file(path: Path) -> str:
    """An instruction file from disk, read up to one byte past the bound and no further."""
    try:
        with path.open("rb") as supplied:
            data = supplied.read(MAX_BYTES + 1)
    except OSError as problem:
        raise _refuse(f"could not read {path}: {problem.strerror or problem}") from None
    if len(data) > MAX_BYTES:
        raise _refuse(f"an instruction file may hold at most {MAX_BYTES} bytes, and {path} holds more")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise _refuse(f"an instruction file must be valid UTF-8 text, and {path} is not") from None
