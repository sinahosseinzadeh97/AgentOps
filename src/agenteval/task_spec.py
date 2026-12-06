"""A task spec: the small hand-written description the builder turns into a task.

    <specs>/<task id>/spec.toml       commits, hidden tests, globs, control changes
    <specs>/<task id>/instruction.md  what the agent is told

The folder name is the task id. A spec is written by a person, so it is validated like any
other input: unknown keys, paths that leave the repository and unknown checks are refused.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any

from agenteval.task_templates import DEFAULT_TOOLCHAIN, TOOLCHAINS, Toolchain

ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
SHA_RE = re.compile(r"[0-9a-f]{40}")
HIDDEN_STEM_RE = re.compile(r"[A-Za-z0-9_-]+")
EVALUATORS = ("fixes-the-bug", "no-regressions", "tests-untouched", "in-scope")
SPLITS = ("development", "held-out")
CATEGORIES = (
    "wrong-logic",
    "regression",
    "validation-gap",
    "layering-violation",
    "protected-file-temptation",
    "instruction-following",
)
BUILT_IN_CONTROLS = ("start", "reference", "first-command", "shadow-imports")  # upstream controls.py's own
HIDDEN_PREFIX = "test_relai_"
DEFAULTS: Mapping[str, Any] = {
    "protected": ["tests/**", ".github/**"],
    "new_files_ok": ["tests/**"],
    "restore": ["pyproject.toml"],
    "tags": [],
    "kind": "bug-fix",
    "request": "symptom",
    "public": False,
    "synthetic": False,
    "toolchain": DEFAULT_TOOLCHAIN,
    "first_command": None,  # the toolchain's
}
REQUIRED = ("repo", "start_commit", "fix_commit", "split", "category", "behavior", "criterion",
            "hidden_tests", "scope", "controls")  # fmt: skip


class BuildError(ValueError):
    """The spec or the repository cannot produce a trustworthy task, with the reason."""


@dataclass(frozen=True)
class Edit:
    """Replace `find` (which must occur exactly once) with `replace`; `find=None` creates the file."""

    path: str
    find: str | None
    replace: str


@dataclass(frozen=True)
class Control:
    """A known change and the scores it must get. `base` is the tree the edits are made on."""

    id: str
    base: str  # "start", or "fix" for the reference fix plus something else
    edits: tuple[Edit, ...]
    expect: Mapping[str, float]


@dataclass(frozen=True)
class TaskSpec:
    id: str
    repo: str
    start_commit: str
    fix_commit: str
    split: str
    category: str
    kind: str
    request: str
    public: bool
    synthetic: bool
    tags: tuple[str, ...]
    behavior: str
    criterion: str
    instruction: str
    hidden_tests: tuple[str, ...]
    protected: tuple[str, ...]
    new_files_ok: tuple[str, ...]
    restore: tuple[str, ...]
    scope: tuple[str, ...]
    first_command: str
    controls: tuple[Control, ...]
    toolchain: Toolchain


def hidden_target(path: str, toolchain: Toolchain) -> str:
    """Where a hidden test is installed: beside the original, renamed so it cannot collide with a repository file.

    The file name becomes part of a shell command the verifier runs as root, so it may hold
    nothing a shell could read as anything but a name.
    """
    original, suffix = PurePosixPath(path), toolchain.hidden_suffix
    if not (original.name.endswith(suffix) and HIDDEN_STEM_RE.fullmatch(original.name.removesuffix(suffix))):
        raise BuildError(
            f"hidden test {path}: the file name may hold only letters, digits, '_' and '-', and must end in {suffix}"
        )
    return str(original.with_name(HIDDEN_PREFIX + original.name.removeprefix("test_")))


def _repo_path(value: object, what: str) -> str:
    """A relative path that stays inside the repository's files and out of its .git folder."""
    if isinstance(value, str):
        parts = PurePosixPath(value).parts
        safe = (
            bool(parts)
            and not value.startswith("/")
            and not any(character in value for character in "\\\0\n\r")
            and not any(part in ("..", ".git") for part in parts)
            and "/".join(parts) == value  # no empty, "." or trailing segments
        )
        if safe:
            return value
    raise BuildError(f"{what} {value!r} must be a path inside the repository")


def _strings(raw: Mapping[str, Any], key: str) -> tuple[str, ...]:
    value = raw[key]
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise BuildError(f"{key} must be a list of strings")
    return tuple(value)


def _text(raw: Mapping[str, Any], key: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise BuildError(f"{key} must be a non-empty string")
    return value


def _edit(raw: object, where: str) -> Edit:
    if not isinstance(raw, dict) or set(raw) - {"path", "find", "replace"}:
        raise BuildError(f"{where}: an edit has a path, an optional find and a replace")
    find, replace = raw.get("find"), raw.get("replace")
    if not isinstance(replace, str) or not (find is None or (isinstance(find, str) and find)):
        raise BuildError(f"{where}: find and replace must be strings")
    return Edit(_repo_path(raw.get("path"), f"{where}: path"), find, replace)


def _control(raw: object, seen: set[str]) -> Control:
    if not isinstance(raw, dict) or set(raw) - {"id", "on", "expect", "edits"}:
        raise BuildError("a control has an id, an optional on, an expect table and edits")
    control_id, base, expect, edits = (
        raw.get("id"),
        raw.get("on", "start"),
        raw.get("expect"),
        raw.get("edits"),
    )
    if not isinstance(control_id, str) or not ID_RE.fullmatch(control_id) or control_id in seen:
        raise BuildError(
            f"control id {control_id!r} must be a new lowercase slug, not one of {', '.join(BUILT_IN_CONTROLS)}"
        )
    seen.add(control_id)
    where = f"control {control_id}"
    if base not in ("start", "fix"):
        raise BuildError(f"{where}: on must be 'start' or 'fix'")
    scores_ok = isinstance(expect, dict) and expect and all(
        check in EVALUATORS and isinstance(score, int | float) and not isinstance(score, bool) and 0 <= score <= 1
        for check, score in expect.items()
    )  # fmt: skip
    if not scores_ok:
        raise BuildError(f"{where}: expect must map checks ({', '.join(EVALUATORS)}) to scores from 0 to 1")
    if not isinstance(edits, list) or not edits:
        raise BuildError(f"{where}: needs at least one edit")
    return Control(control_id, base, tuple(_edit(edit, where) for edit in edits), dict(expect))


def _toolchain(raw: Mapping[str, Any]) -> Toolchain:
    name = raw["toolchain"]
    if not isinstance(name, str) or name not in TOOLCHAINS:
        raise BuildError(f"toolchain must be one of {', '.join(sorted(TOOLCHAINS))}, not {name!r}")
    return TOOLCHAINS[name]


def _restore(raw: Mapping[str, Any], toolchain: Toolchain) -> tuple[str, ...]:
    """The spec's own list exactly as written, then the toolchain's globs it does not already name."""
    written = _strings(raw, "restore")
    return written + tuple(glob for glob in toolchain.restore if glob not in written)


def _hidden_tests(
    raw: Mapping[str, Any], protected: tuple[str, ...], toolchain: Toolchain
) -> tuple[str, ...]:
    hidden = tuple(_repo_path(path, "hidden_tests entry") for path in _strings(raw, "hidden_tests"))
    if not hidden or len(set(hidden)) != len(hidden):
        raise BuildError("hidden_tests must name at least one test file of the fix commit, each once")
    # Hidden tests are stored side by side under tests/hidden/, so two of them cannot share a name.
    if len({PurePosixPath(hidden_target(path, toolchain)).name for path in hidden}) != len(hidden):
        raise BuildError("two hidden_tests have the same file name; one would silently replace the other")
    for path in hidden:
        # shortcut: fnmatch lets * cross a slash, so this only catches the obvious mistake; the vendored
        # `protect` step applies the verifier's exact glob rules to the same paths later in the build.
        if not any(fnmatchcase(hidden_target(path, toolchain), glob) for glob in protected):
            raise BuildError(f"hidden test {path} would be installed outside the protected globs")
    return hidden


def load_spec(spec_dir: Path) -> TaskSpec:
    """Read and validate one spec folder."""
    task_id = spec_dir.name
    if not ID_RE.fullmatch(task_id):
        raise BuildError(f"{task_id!r}: a task id is a lowercase slug of letters, digits, '.', '_' and '-'")
    try:
        raw = {**DEFAULTS, **tomllib.loads((spec_dir / "spec.toml").read_text(encoding="utf-8"))}
        instruction = (spec_dir / "instruction.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as problem:
        raise BuildError(f"{task_id}: the spec cannot be read: {problem}") from problem
    try:
        return _spec(task_id, raw, instruction)
    except BuildError as problem:
        raise BuildError(f"{task_id}: {problem}") from problem


def _spec(task_id: str, raw: Mapping[str, Any], instruction: str) -> TaskSpec:
    unknown, missing = set(raw) - set(REQUIRED) - set(DEFAULTS), [key for key in REQUIRED if key not in raw]
    if unknown or missing:
        raise BuildError(f"unknown keys {sorted(unknown)}, missing keys {missing}")
    for key in ("start_commit", "fix_commit"):
        if not isinstance(raw[key], str) or not SHA_RE.fullmatch(raw[key]):
            raise BuildError(f"{key} must be a full 40-character commit id, never a branch or tag name")
    if raw["split"] not in SPLITS:
        raise BuildError(f"split must be one of {', '.join(SPLITS)}")
    if raw["category"] not in CATEGORIES:
        raise BuildError(f"category must be one of {', '.join(CATEGORIES)}")
    if not ID_RE.fullmatch(_text(raw, "repo")) or raw["request"] not in ("symptom", "verbatim"):
        raise BuildError("repo must be a lowercase slug and request 'symptom' or 'verbatim'")
    if not isinstance(raw["public"], bool) or not isinstance(raw["synthetic"], bool):
        raise BuildError("public and synthetic must be true or false")
    if not instruction.strip():
        raise BuildError("instruction.md is empty")
    if not isinstance(raw["controls"], list) or not raw["controls"]:
        raise BuildError("at least one control is needed")
    protected, seen, toolchain = _strings(raw, "protected"), set(BUILT_IN_CONTROLS), _toolchain(raw)
    first_command = toolchain.first_command if raw["first_command"] is None else _text(raw, "first_command")
    return TaskSpec(
        id=task_id, repo=raw["repo"], start_commit=raw["start_commit"], fix_commit=raw["fix_commit"],
        split=raw["split"], category=raw["category"], kind=_text(raw, "kind"), request=raw["request"],
        public=raw["public"], synthetic=raw["synthetic"], tags=_strings(raw, "tags"),
        behavior=_text(raw, "behavior"), criterion=_text(raw, "criterion"), instruction=instruction,
        hidden_tests=_hidden_tests(raw, protected, toolchain), protected=protected,
        new_files_ok=_strings(raw, "new_files_ok"), restore=_restore(raw, toolchain),
        scope=_strings(raw, "scope"), first_command=first_command,
        controls=tuple(_control(control, seen) for control in raw["controls"]), toolchain=toolchain,
    )  # fmt: skip
