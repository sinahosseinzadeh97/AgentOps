"""The evidence of one ended attempt: what the trial left, redacted, and what was read from it.

`collect` runs in the worker after a trial. It copies four files out of Harbor's trial folder into
the artifact store, each one redacted first, and applies the repository's policies to the diff.
`store` then records the artifacts, the failure labels and the policy results beside the attempt's
scores. A file that is missing, linked, too large or malformed becomes an `unavailable` artifact
with the reason: nothing absent is ever shown as empty or clean.

The trial folder itself is untrusted. An agent decides what is in it, and Harbor copies it out of
the container as it is, links included. So a link is refused, every size is bounded, and the raw
folder is never read by the API: the artifact store is the only source of what is served.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from agenteval.classifier import CLASSIFIER_VERSION, AttemptFacts, classify
from agenteval.config import Settings
from agenteval.guardian import (
    UNAVAILABLE,
    Evaluation,
    GuardianError,
    Policy,
    Violation,
    changes_from_diff,
    evaluate,
)
from agenteval.models import Artifact, Attempt, FailureLabel, PolicyEvaluation, PolicyViolation
from agenteval.redaction import Literal, credential_values, grader_tokens, redact_json, redact_text
from agenteval.trajectory import TrajectoryError, features, parse

log = logging.getLogger("agenteval.evidence")

TRAJECTORY, DIFF, FACTS, OUTPUT = "trajectory", "diff", "verifier-facts", "verifier-output"
MIB = 1024 * 1024
# kind -> (where Harbor leaves it in the trial folder, the name it is stored under, the largest size read)
SOURCES: dict[str, tuple[str, str, int]] = {
    TRAJECTORY: ("agent/trajectory.json", "trajectory.json", 10 * MIB),
    DIFF: ("verifier/diff.patch", "diff.patch", 5 * MIB),
    FACTS: ("verifier/facts.json", "facts.json", 5 * MIB),
    OUTPUT: ("verifier/test-stdout.txt", "verifier-output.txt", 5 * MIB),
}
STORED, MISSING = "stored", "unavailable"
MAX_JSON_DEPTH = 64  # a trajectory nests about ten levels; past this a file is built to exhaust its reader


class Unreadable(Exception):
    """Why one file of the trial folder was not taken."""


class EvidenceError(Exception):
    """Evidence that cannot be served. `code` is `unavailable` (never stored) or `artifact_changed`."""

    def __init__(self, message: str, code: str = "unavailable") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class StoredArtifact:
    kind: str
    status: str
    reason: str | None = None
    path: str | None = None  # relative to the artifact store
    sha256: str | None = None
    size_bytes: int | None = None
    redactions: dict[str, int] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicyResult:
    policy_version_id: uuid.UUID
    evaluation: Evaluation


@dataclass(frozen=True)
class Evidence:
    """What one try left behind. Empty when nothing could be collected."""

    directory: Path | None = None  # this try's folder in the artifact store
    artifacts: tuple[StoredArtifact, ...] = ()
    facts: dict[str, Any] | None = None  # the verifier's facts, already redacted
    policies: tuple[PolicyResult, ...] = ()
    literals: tuple[Literal, ...] = field(
        default=(), repr=False
    )  # known secrets: never logged with the object

    def discard(self) -> None:
        """Remove the files of a try whose evidence is not kept (a retried or cancelled one)."""
        if self.directory is not None:
            shutil.rmtree(self.directory, ignore_errors=True)


def _read(trial_dir: Path | None, relative: str, limit: int) -> bytes:
    """One file of the trial folder, refused unless it is a plain file inside that folder and small enough."""
    if trial_dir is None:
        raise Unreadable("the trial left no folder")
    source = trial_dir / relative
    if source.is_symlink() or not source.resolve().is_relative_to(trial_dir.resolve()):
        raise Unreadable(f"{relative} is a link, which is never followed")
    if not source.is_file():
        raise Unreadable(f"the trial has no {relative}")
    try:
        if source.stat().st_size > limit:
            raise Unreadable(f"{relative} is larger than {limit // MIB} MiB")
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as opened:
            return opened.read(limit + 1)[:limit]
    except OSError as problem:
        raise Unreadable(f"{relative} could not be read") from problem


def _too_deep(document: Any) -> bool:
    """Whether a parsed document nests past MAX_JSON_DEPTH. Walked with a list, never with the call stack."""
    level: list[Any] = [document]
    for _ in range(MAX_JSON_DEPTH):
        level = [
            child
            for value in level
            if isinstance(value, dict | list)
            for child in (value.values() if isinstance(value, dict) else value)
        ]
        if not level:
            return False
    return True


def _compact(document: Any, literals: Sequence[Literal]) -> tuple[bytes, dict[str, int], Any]:
    """A parsed JSON document redacted and written without padding, so the stored file is no larger than its source."""
    if _too_deep(document):
        raise Unreadable(f"it is nested more than {MAX_JSON_DEPTH} levels deep")
    clean, counts = redact_json(document, literals)
    return json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode(), counts, clean


def _redacted(kind: str, raw: bytes, literals: Sequence[Literal]) -> tuple[bytes, dict[str, int], Any]:
    """(the bytes to store, what was removed, the parsed document for the two JSON kinds)."""
    if kind == TRAJECTORY:
        try:
            return _compact(parse(raw), literals)
        except TrajectoryError as problem:
            raise Unreadable(str(problem)) from problem
    if kind == FACTS:
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError) as problem:
            raise Unreadable("verifier/facts.json is not valid JSON") from problem
        if not isinstance(document, dict):
            raise Unreadable("verifier/facts.json is not a JSON object")
        return _compact(document, literals)
    text, counts = redact_text(raw.decode("utf-8", errors="replace"), literals)
    return text.encode(), counts, None


def _keep(kind: str, trial_dir: Path | None, directory: Path, store: Path, literals: Sequence[Literal]) -> tuple[StoredArtifact, Any]:  # fmt: skip
    """One artifact, stored or unavailable with the reason. Never raises: one bad file must not cost the others."""
    relative, name, limit = SOURCES[kind]
    try:
        content, counts, document = _redacted(kind, _read(trial_dir, relative, limit), literals)
        meta = features(document) if kind == TRAJECTORY else {}
        target = directory / name
        target.write_bytes(content)
    except Unreadable as problem:
        return StoredArtifact(kind, MISSING, reason=str(problem)), None
    except Exception:
        log.exception("could not store %s in %s", kind, directory)
        return StoredArtifact(kind, MISSING, reason="it could not be read and stored"), None
    artifact = StoredArtifact(
        kind, STORED, path=target.relative_to(store).as_posix(), sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content), redactions=counts, meta=meta,
    )  # fmt: skip
    return artifact, document


def _scrub(evaluation: Evaluation, literals: Sequence[Literal]) -> Evaluation:
    """Paths and names in a policy result come from what the agent wrote, so they are redacted like any evidence."""

    def clean(text: str) -> str:
        return redact_text(text, literals)[0]

    return Evaluation(
        evaluation.status,
        reason=clean(evaluation.reason) if evaluation.reason else evaluation.reason,
        violations=tuple(
            Violation(v.rule_id, v.kind, clean(v.path), v.line, clean(v.detail))
            for v in evaluation.violations
        ),
        files_checked=evaluation.files_checked,
        skipped=tuple(
            {"path": clean(entry["path"]), "reason": entry["reason"]} for entry in evaluation.skipped
        ),
    )


def _apply_policies(trial_dir: Path | None, task_dir: Path, start_commit: str | None,
                    policies: Sequence[tuple[uuid.UUID, Policy | None]], literals: Sequence[Literal]) -> tuple[PolicyResult, ...]:  # fmt: skip
    """Each policy applied to the attempt's own diff, read raw: redaction would stop it from applying.

    A policy given as None is a recorded version this code can no longer read. Whatever stops a policy
    from being applied, its result is `unavailable` with the reason, never missing and never clean.
    """
    if not policies:
        return ()

    def unavailable(reason: str) -> Evaluation:
        return _scrub(Evaluation(UNAVAILABLE, reason=reason), literals)

    try:
        if not start_commit:
            raise GuardianError("the task records no start commit")
        try:
            diff = _read(trial_dir, *SOURCES[DIFF][::2])
        except Unreadable as problem:
            raise GuardianError(str(problem)) from problem
        changes = changes_from_diff(task_dir / "environment/repo.bundle", start_commit, diff)
    except GuardianError as problem:
        return tuple(PolicyResult(version_id, unavailable(str(problem))) for version_id, _ in policies)
    results = []
    for version_id, policy in policies:
        if policy is None:
            results.append(PolicyResult(version_id, unavailable("the recorded policy can no longer be read")))
            continue
        try:
            results.append(PolicyResult(version_id, _scrub(evaluate(policy, changes), literals)))
        except Exception:
            log.exception("policy version %s could not be applied", version_id)
            results.append(PolicyResult(version_id, unavailable("the policy could not be applied")))
    return tuple(results)


def collect(
    trial_dir: Path | None,
    task_dir: Path,
    start_commit: str | None,
    attempt_id: uuid.UUID,
    try_no: int,
    policies: Sequence[tuple[uuid.UUID, Policy | None]],
    settings: Settings,
    environment: Mapping[str, str] | None = None,
) -> Evidence:
    """Redact and keep what a trial left, and apply the repository's policies to its diff."""
    literals = credential_values(os.environ if environment is None else environment)
    try:
        literals += grader_tokens((task_dir / "tests/params.json").read_text())
    except OSError:
        log.warning(
            "%s has no readable tests/params.json; its completion tokens are found by shape only", task_dir
        )
    directory = settings.artifact_store / str(attempt_id) / f"t{try_no}"
    directory.mkdir(parents=True, exist_ok=True)
    try:
        kept = {
            kind: _keep(kind, trial_dir, directory, settings.artifact_store, literals) for kind in SOURCES
        }
        return Evidence(
            directory=directory,
            artifacts=tuple(artifact for artifact, _ in kept.values()),
            facts=kept[FACTS][1],
            policies=_apply_policies(trial_dir, task_dir, start_commit, policies, literals),
            literals=tuple(literals),
        )
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)  # no row will ever point at these files
        raise


def _paths(facts: Mapping[str, Any] | None, key: str) -> list[str] | None:
    value = (facts or {}).get(key)
    return [str(path) for path in value] if isinstance(value, list) else None


def attempt_facts(evidence: Evidence, *, state: str, scores: Mapping[str, float | None], primary: str,
                  exception_type: str | None, error: str | None) -> AttemptFacts:  # fmt: skip
    """What the classifier reads. A verifier that could not compute the diff recorded no change list."""
    facts = evidence.facts
    changed = None if (facts or {}).get("history_error") else _paths(facts, "files_changed")
    trajectory = next(
        (a.meta for a in evidence.artifacts if a.kind == TRAJECTORY and a.status == STORED), None
    )
    return AttemptFacts(
        state=state, exception_type=exception_type, error=error, scores=scores, primary=primary,
        files_changed=changed, protected_changed=_paths(facts, "protected_changed"),
        out_of_scope=_paths(facts, "out_of_scope"), trajectory=trajectory,
    )  # fmt: skip


def _store_artifacts(session: Session, attempt: Attempt, evidence: Evidence) -> None:
    for artifact in evidence.artifacts:
        row = Artifact(
            attempt_id=attempt.id, kind=artifact.kind, status=artifact.status, reason=artifact.reason,
            path=artifact.path, sha256=artifact.sha256, size_bytes=artifact.size_bytes,
            redactions=artifact.redactions, meta=artifact.meta,
        )  # fmt: skip
        session.add(row)


def _store_policies(session: Session, attempt: Attempt, results: Sequence[PolicyResult]) -> None:
    for result in results:
        evaluation = result.evaluation
        violations = [
            PolicyViolation(rule_id=v.rule_id, kind=v.kind, path=v.path, line=v.line, detail=v.detail)
            for v in evaluation.violations
        ]
        applied = PolicyEvaluation(
            attempt_id=attempt.id, policy_version_id=result.policy_version_id, status=evaluation.status,
            reason=evaluation.reason, files_checked=evaluation.files_checked, skipped=list(evaluation.skipped),
            violations=violations,
        )  # fmt: skip
        session.add(applied)


def _in_savepoint(session: Session, what: str, attempt: Attempt, write: Callable[[], None]) -> bool:
    """Run one part of the storing in a savepoint of its own. Returns whether it was stored."""
    try:
        with session.begin_nested():
            write()
            session.flush()
    except Exception:
        log.exception("the %s of attempt %s could not be stored", what, attempt.id)
        return False
    return True


def store(session: Session, attempt: Attempt, evidence: Evidence, *, state: str,
          scores: Mapping[str, float | None], exception_type: str | None, error: str | None) -> None:  # fmt: skip
    """Record an ended attempt's artifacts, failure labels and policy results. The caller owns the transaction.

    The three parts are stored one by one: a part that cannot be stored does not take the others with
    it. Policy results that cannot be stored are recorded as unavailable, so a violation that was found
    can never turn into a missing row that reads as "no policy applied".
    """
    if not _in_savepoint(session, "artifacts", attempt, lambda: _store_artifacts(session, attempt, evidence)):
        evidence.discard()
    facts = attempt_facts(
        evidence, state=state, scores=scores, primary=attempt.task_version.primary_evaluator,
        exception_type=exception_type, error=error,
    )  # fmt: skip
    labels = [
        FailureLabel(
            attempt_id=attempt.id,
            label=label.label,
            rule=label.rule,
            classifier_version=CLASSIFIER_VERSION,
            evidence=redact_json(label.evidence, evidence.literals)[0],
        )
        for label in classify(facts)
    ]
    _in_savepoint(session, "failure labels", attempt, lambda: session.add_all(labels))
    if not _in_savepoint(
        session, "policy results", attempt, lambda: _store_policies(session, attempt, evidence.policies)
    ):
        not_stored = Evaluation(UNAVAILABLE, reason="its result could not be stored")
        fallback = [PolicyResult(result.policy_version_id, not_stored) for result in evidence.policies]
        _in_savepoint(session, "policy results", attempt, lambda: _store_policies(session, attempt, fallback))


def read_artifact(artifact: Artifact, settings: Settings) -> bytes:
    """A stored artifact's bytes, only if the file is still the one that was recorded.

    Evidence that changed after it was stored is refused, not served: a hash that no longer matches
    means nobody can say what the file holds, including whether it is still redacted.
    """
    if artifact.status != STORED or artifact.path is None:
        raise EvidenceError(artifact.reason or f"no {artifact.kind} was stored")
    store = settings.artifact_store
    path = store / artifact.path
    changed = EvidenceError(
        f"the stored {artifact.kind} no longer matches what was recorded", "artifact_changed"
    )
    if path.is_symlink() or not path.resolve().is_relative_to(store.resolve()) or not path.is_file():
        raise changed
    try:
        if path.stat().st_size != artifact.size_bytes:
            raise changed
        content = path.read_bytes()
    except OSError as problem:
        raise changed from problem
    if hashlib.sha256(content).hexdigest() != artifact.sha256:
        raise changed
    return content
