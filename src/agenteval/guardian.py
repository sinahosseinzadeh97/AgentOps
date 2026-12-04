"""The Architecture Guardian: versioned policies applied to what an attempt changed.

A policy is evaluated on the host, from the task's start commit and the attempt's diff. The changed
files are rebuilt with git plumbing in a private index (no checkout, no hooks, no configuration) and
read with `ast`; nothing an agent wrote is ever imported or run. Only lines the attempt added or
changed are reported, so a rule broken before the attempt is not the attempt's violation.

This is a linter, not a sandbox. It reads imports and calls as they are written: a name built at
run time, a `getattr` chain or an `exec` gets past it. A computed import is reported as unreadable
instead of being passed as clean, and a file it cannot read (unparsable, not text, too long, or a
link whose content the diff does not carry) is listed as skipped.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import tempfile
import tomllib
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agenteval.builder import BuildError, _git, _init_bare
from agenteval.models import PolicyVersion

IMPORT, LAYERS, PATH, CALL, TEXT = (
    "forbidden-import",
    "layers",
    "forbidden-path",
    "forbidden-call",
    "forbidden-text",
)
NAMES_KEY = {IMPORT: "modules", CALL: "calls", TEXT: "patterns"}  # the key that lists what a rule forbids
KINDS = (IMPORT, LAYERS, PATH, CALL, TEXT)
PYTHON_KINDS = frozenset({IMPORT, LAYERS, CALL})
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DYNAMIC_IMPORTS = frozenset({"__import__", "importlib.import_module", "importlib.__import__"})
MAX_FILE_BYTES = 1024 * 1024  # a changed file larger than this is skipped, not read
MAX_FILE_LINES = 20_000  # comparing two files line by line costs time that grows faster than their length
# The line breaks Python's own parser counts. `str.splitlines` also breaks on form feeds and a few other
# characters, which would number lines differently from `ast` and move a violation off its line.
LINE_BREAK = re.compile(r"\r\n|\r|\n")
BINARY_PATCH = re.compile(rb"^GIT binary patch$", re.MULTILINE)
PYTHON_SHEBANG = re.compile(rb"#![^\n]*python")
MAX_DIFF_BYTES = 5 * 1024 * 1024
MAX_CHANGED_FILES = 2000
REGULAR_FILE_MODES = frozenset({"100644", "100755"})
EVALUATED, UNAVAILABLE = "evaluated", "unavailable"


class PolicyError(ValueError):
    """The policy file is not one this engine accepts, with the reason."""


class GuardianError(Exception):
    """Why a policy could not be applied to an attempt. The evaluation is then unavailable, never clean."""


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    paths: tuple[str, ...]
    names: tuple[str, ...] = ()  # modules, calls or text patterns, by kind
    layers: tuple[tuple[str, ...], ...] = ()  # lowest first
    reason: str = ""


@dataclass(frozen=True)
class Policy:
    name: str
    repo: str
    description: str
    rules: tuple[Rule, ...]

    @property
    def content(self) -> dict[str, Any]:
        """The policy as stored: the same keys a policy file has, in a fixed form."""
        rules = []
        for rule in self.rules:
            entry: dict[str, Any] = {
                "id": rule.id,
                "kind": rule.kind,
                "paths": list(rule.paths),
                "reason": rule.reason,
            }
            if rule.kind in NAMES_KEY:
                entry[NAMES_KEY[rule.kind]] = list(rule.names)
            if rule.kind == LAYERS:
                entry["layers"] = [list(layer) for layer in rule.layers]
            rules.append(entry)
        return {"name": self.name, "repo": self.repo, "description": self.description, "rules": rules}


@dataclass(frozen=True)
class Change:
    """One path an attempt changed. Content is None when there is none to read: deleted, or not a regular file."""

    path: str
    before: bytes | None
    after: bytes | None
    status: str = ""  # added, changed or deleted

    def __post_init__(self) -> None:
        if not self.status:
            status = "added" if self.before is None else "deleted" if self.after is None else "changed"
            object.__setattr__(self, "status", status)


@dataclass(frozen=True)
class Violation:
    rule_id: str
    kind: str
    path: str
    line: int | None  # None for a rule about the path itself
    detail: str


@dataclass(frozen=True)
class Evaluation:
    status: str
    reason: str | None = None
    violations: tuple[Violation, ...] = ()
    files_checked: int = 0
    skipped: tuple[dict[str, str], ...] = field(default=())


# --- policies ---------------------------------------------------------------------------------------


def _strings(value: object, minimum: int = 1) -> tuple[str, ...] | None:
    if (
        not isinstance(value, list)
        or len(value) < minimum
        or any(not isinstance(v, str) or not v for v in value)
    ):
        return None
    return tuple(value)


def _load_rule(raw: object) -> Rule:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not NAME.match(raw["id"]):
        raise PolicyError("every rule needs an id of lower-case letters, digits, dots and dashes")
    rule_id, kind = raw["id"], raw.get("kind")
    if kind not in KINDS:
        raise PolicyError(f"rule {rule_id}: kind must be one of {', '.join(KINDS)}")
    listed = NAMES_KEY.get(kind, "layers" if kind == LAYERS else None)
    unknown = set(raw) - {"id", "kind", "paths", "reason", listed}
    if unknown:
        raise PolicyError(f"rule {rule_id}: unknown key(s): {', '.join(sorted(unknown))}")
    paths = _strings(raw.get("paths", ["**"] if kind != PATH else None))
    if paths is None:
        raise PolicyError(
            f"rule {rule_id}: paths must be a non-empty list of globs (a {PATH} rule has no default)"
        )
    names: tuple[str, ...] = ()
    layers: tuple[tuple[str, ...], ...] = ()
    if kind in NAMES_KEY:
        found = _strings(raw.get(listed))
        if found is None:
            raise PolicyError(f"rule {rule_id}: {listed} must be a non-empty list of non-empty strings")
        names = found
    if kind == LAYERS:
        given = raw.get("layers")
        parsed = [_strings(layer) for layer in given] if isinstance(given, list) else []
        if len(parsed) < 2 or any(layer is None for layer in parsed):
            raise PolicyError(
                f"rule {rule_id}: layers needs at least two layers, each a non-empty list of modules"
            )
        layers = tuple(layer for layer in parsed if layer is not None)
    reason = raw.get("reason", "")
    if not isinstance(reason, str):
        raise PolicyError(f"rule {rule_id}: reason must be text")
    return Rule(rule_id, kind, paths, names, layers, reason)


def load_policy(content: Mapping[str, Any]) -> Policy:
    """Validate a policy. Anything unexpected is refused: a misspelled key must not silently disable a rule."""
    unknown = set(content) - {"name", "repo", "description", "rules"}
    if unknown:
        raise PolicyError(f"unknown key(s) in the policy: {', '.join(sorted(unknown))}")
    name, repo, description = content.get("name"), content.get("repo"), content.get("description", "")
    if not isinstance(name, str) or not NAME.match(name):
        raise PolicyError("the policy's name must be lower-case letters, digits, dots and dashes")
    if not isinstance(repo, str) or not repo or not isinstance(description, str):
        raise PolicyError("the policy needs a repo, and its description must be text")
    raw_rules = content.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise PolicyError("a policy needs at least one rule")
    rules = tuple(_load_rule(raw) for raw in raw_rules)
    ids = [rule.id for rule in rules]
    for rule_id in ids:
        if ids.count(rule_id) > 1:
            raise PolicyError(f"rule id {rule_id} is used more than once")
    return Policy(name, repo, description, rules)


def read_policy(path: Path) -> Policy:
    try:
        return load_policy(tomllib.loads(path.read_text()))
    except (OSError, tomllib.TOMLDecodeError) as problem:
        raise PolicyError(f"{path.name} cannot be read: {problem}") from problem


def add_policy(session: Session, policy: Policy) -> PolicyVersion:
    """Record a policy. Content equal to the newest version is that version; anything else is the next one.

    Going back to earlier content is therefore a new version too: the newest version is always the one
    that is applied, and it is always what the file last said.
    """
    content = policy.content
    content_hash = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    newest = session.scalars(
        select(PolicyVersion)
        .where(PolicyVersion.name == policy.name)
        .order_by(PolicyVersion.version.desc())
        .limit(1)
    ).first()
    if newest and newest.content_hash == content_hash:
        return newest
    version = PolicyVersion(
        id=uuid.uuid4(), name=policy.name, version=(newest.version if newest else 0) + 1, repo=policy.repo,
        content=content, content_hash=content_hash,
    )  # fmt: skip
    session.add(version)
    session.flush()
    return version


def policies_for(session: Session, repo: str) -> list[PolicyVersion]:
    """The newest version of every policy written for this repository."""
    newest = (
        select(PolicyVersion.name, func.max(PolicyVersion.version).label("version"))
        .where(PolicyVersion.repo == repo)
        .group_by(PolicyVersion.name)
        .subquery()
    )
    statement = (
        select(PolicyVersion)
        .join(newest, (PolicyVersion.name == newest.c.name) & (PolicyVersion.version == newest.c.version))
        .order_by(PolicyVersion.name)
    )
    return list(session.scalars(statement))


# --- reading source ---------------------------------------------------------------------------------


@lru_cache(maxsize=512)
def _glob(pattern: str) -> re.Pattern[str]:
    """`**` crosses directories, `*` and `?` stay inside one path segment: the meaning the verifier's globs have."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(
        out, re.DOTALL
    )  # a path may hold a newline; `.` and the end of the pattern must not stop at it


def matches(path: str, patterns: Iterable[str]) -> bool:
    return any(_glob(pattern).fullmatch(path) for pattern in patterns)


def _within(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


@dataclass(frozen=True)
class _Use:
    """An import or a call as written: the names it could mean, and the lines of its statement."""

    names: tuple[str, ...]  # empty for an import whose target is computed at run time
    line: int
    end: int


def _dotted(node: ast.expr) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join((node.id, *reversed(parts))) if isinstance(node, ast.Name) else None


def _module_of(path: str) -> tuple[str, str]:
    """(module, package) a source path stands for, relative to the repository root."""
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        return ".".join(parts[:-1]), ".".join(parts[:-1])
    return ".".join(parts), ".".join(parts[:-1])


def _scan(tree: ast.AST, path: str) -> tuple[list[_Use], list[_Use]]:
    """Every import and every call in a module, at any depth, with local aliases resolved."""
    package = _module_of(path)[1].split(".") if _module_of(path)[1] else []
    imports: list[_Use] = []
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        span = (getattr(node, "lineno", 0), getattr(node, "end_lineno", None) or getattr(node, "lineno", 0))
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(_Use((alias.name,), *span))
                aliases[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom):
            above = package[: max(len(package) - (node.level - 1), 0)] if node.level else []
            base = ".".join((*above, *((node.module or "").split(".") if node.module else [])))
            for alias in node.names:
                full = f"{base}.{alias.name}" if base else alias.name
                imports.append(
                    _Use(tuple(name for name in (base, full) if name and not name.endswith("*")), *span)
                )
                aliases[alias.asname or alias.name] = full
    calls: list[_Use] = []
    for node in ast.walk(tree):
        name = _dotted(node.func) if isinstance(node, ast.Call) else None
        if name is None:
            continue
        head, _, rest = name.partition(".")
        resolved = aliases.get(head, head) + (f".{rest}" if rest else "")
        span = (node.lineno, node.end_lineno or node.lineno)
        calls.append(_Use((resolved,), *span))
        if resolved in DYNAMIC_IMPORTS:
            target = node.args[0] if node.args else None
            literal = isinstance(target, ast.Constant) and isinstance(target.value, str)
            imports.append(_Use((target.value,) if literal else (), *span))
    return imports, calls


def _changed_lines(before: str | None, after: str) -> set[int]:
    """Line numbers of `after` that the change added or rewrote. Every line, for a file that is new."""
    lines = LINE_BREAK.split(after)
    if before is None:
        return set(range(1, len(lines) + 1))
    changed: set[int] = set()
    for tag, _, _, start, end in difflib.SequenceMatcher(None, LINE_BREAK.split(before), lines).get_opcodes():
        if tag in ("replace", "insert"):
            changed.update(range(start + 1, end + 1))
    return changed


def _layer(module: str, layers: Sequence[Sequence[str]]) -> tuple[int, str] | None:
    """(layer index, listed module) of the most specific entry that contains `module`."""
    found = [
        (index, entry) for index, layer in enumerate(layers) for entry in layer if _within(module, entry)
    ]
    return max(found, key=lambda item: len(item[1])) if found else None


def _python_findings(rule: Rule, path: str, imports: list[_Use], calls: list[_Use]) -> list[tuple[_Use, str]]:
    if rule.kind == CALL:
        return [(call, f"calls {call.names[0]}") for call in calls if call.names[0] in rule.names]
    if rule.kind == IMPORT:
        findings = []
        for use in imports:
            hit = next((name for name in use.names if any(_within(name, bad) for bad in rule.names)), None)
            if hit or not use.names:
                findings.append(
                    (use, f"imports {hit}" if hit else "imports a module whose name is computed at run time")
                )
        return findings
    module = _module_of(path)[0]
    own = _layer(module, rule.layers)
    findings = []
    for use in imports if own else []:
        targets = [layer for name in use.names if (layer := _layer(name, rule.layers))]
        target = max(targets, key=lambda item: len(item[1]), default=None)
        if not use.names:
            findings.append((use, "imports a module whose name is computed at run time"))
        elif target and target[0] >= own[0] and not _within(module, target[1]):
            findings.append(
                (use, f"{module} (layer {own[0] + 1}) imports {target[1]} (layer {target[0] + 1})")
            )
    return findings


def _decode(content: bytes | None) -> str | None:
    try:
        return None if content is None else content.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _read_file(policy: Policy, change: Change) -> tuple[list[Violation], str | None]:
    """Violations on the lines this change added or rewrote, and why the file was skipped if it was."""
    rules = [rule for rule in policy.rules if rule.kind != PATH and matches(change.path, rule.paths)]
    if (
        change.after is None
    ):  # deleted: nothing to read. A link or a submodule: something, and not in the diff
        unread = rules and change.status != "deleted"
        return [], "it is not a regular file, so its content was not read" if unread else None
    is_python = change.path.endswith(".py") or PYTHON_SHEBANG.match(change.after) is not None
    rules = [rule for rule in rules if is_python or rule.kind not in PYTHON_KINDS]
    if not rules:
        return [], None
    if len(change.after) > MAX_FILE_BYTES:
        return [], "it is larger than 1 MiB"
    after = _decode(change.after)
    if after is None:
        return [], "it is not UTF-8 text"
    lines = LINE_BREAK.split(after)
    if len(lines) > MAX_FILE_LINES:
        return [], f"it has more than {MAX_FILE_LINES} lines"
    changed = _changed_lines(_decode(change.before), after)
    violations: list[Violation] = []
    skipped = None
    scanned: tuple[list[_Use], list[_Use]] | None = None
    if any(rule.kind in PYTHON_KINDS for rule in rules):
        try:
            scanned = _scan(ast.parse(after), change.path)  # parsed, never compiled or run
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            skipped = "it could not be parsed as Python"
    for rule in rules:
        if rule.kind == TEXT:
            violations += [
                Violation(rule.id, rule.kind, change.path, number, f"adds a line containing {pattern!r}")
                for number, line in enumerate(lines, start=1)
                for pattern in rule.names
                if number in changed and pattern in line
            ]
        elif scanned:
            violations += [
                Violation(rule.id, rule.kind, change.path, use.line, detail)
                for use, detail in _python_findings(rule, change.path, *scanned)
                if changed.intersection(range(use.line, use.end + 1))
            ]
    return violations, skipped


def evaluate(policy: Policy, changes: Sequence[Change]) -> Evaluation:
    """Apply a policy to what an attempt changed. Pure: it reads the given content and nothing else."""
    order = {rule.id: index for index, rule in enumerate(policy.rules)}
    violations: set[Violation] = set()
    skipped = []
    for change in changes:
        violations.update(
            Violation(rule.id, rule.kind, change.path, None, change.status)
            for rule in policy.rules
            if rule.kind == PATH and matches(change.path, rule.paths)
        )
        found, reason = _read_file(policy, change)
        violations.update(found)
        if reason:
            skipped.append({"path": change.path, "reason": reason})
    ordered = sorted(violations, key=lambda v: (v.path, v.line or 0, order[v.rule_id], v.detail))
    return Evaluation(
        EVALUATED,
        violations=tuple(ordered),
        files_checked=len(changes),
        skipped=tuple(sorted(skipped, key=lambda entry: entry["path"])),
    )


# --- from the start commit and the attempt's diff ---------------------------------------------------


def changes_from_diff(bundle: Path, start_commit: str, diff: bytes) -> list[Change]:
    """Every path the diff changes, with its content before and after. GuardianError when it cannot be applied.

    The diff is applied to a private index in a scratch repository that holds the task's bundle. There
    is no working tree, so no file is written, no filter runs and no path can leave the repository.
    """
    head = diff[:200].decode(errors="replace").strip()
    if head == "(no changes)":
        return []
    if head.startswith("(could not compute"):
        raise GuardianError("the verifier could not compute the attempt's diff")
    if len(diff) > MAX_DIFF_BYTES:
        raise GuardianError("the diff is larger than 5 MiB")
    if BINARY_PATCH.search(diff):
        # The verifier writes a text diff. A binary patch can declare a file thousands of times its own
        # size, and git would inflate all of it in memory before any limit here could apply.
        raise GuardianError("the diff carries a binary patch, which is not applied")
    with tempfile.TemporaryDirectory(prefix="aes-guardian-") as scratch:
        try:
            repo = _init_bare(Path(scratch) / "scratch.git")
            index = Path(scratch) / "index"
            _git(repo, "bundle", "unbundle", str(bundle.resolve()))
            _git(repo, "read-tree", start_commit, index=index)
        except (BuildError, OSError) as problem:
            raise GuardianError(f"the task's start commit could not be read: {problem}") from problem
        try:
            _git(repo, "apply", "--cached", "--whitespace=nowarn", "-", stdin=diff, index=index)
            tree = _git(repo, "write-tree", index=index).decode().strip()
            listed = _git(repo, "diff-tree", "-r", "-z", "--no-renames", start_commit, tree).decode(
                errors="replace"
            )
        except BuildError as problem:
            raise GuardianError("the diff did not apply to the task's start commit") from problem
        fields = listed.split("\0")
        entries = list(zip(fields[0::2], fields[1::2], strict=False))
        if len(entries) > MAX_CHANGED_FILES:
            raise GuardianError(f"the diff changes more than {MAX_CHANGED_FILES} files")
        changes = []
        for meta, path in entries:
            old_mode, new_mode, old_blob, new_blob, status = meta.lstrip(":").split(" ")
            before = _git(repo, "cat-file", "blob", old_blob) if old_mode in REGULAR_FILE_MODES else None
            after = _git(repo, "cat-file", "blob", new_blob) if new_mode in REGULAR_FILE_MODES else None
            named = {"A": "added", "D": "deleted"}.get(status[:1], "changed")
            changes.append(Change(path, before, after, named))
    return sorted(changes, key=lambda change: change.path)
