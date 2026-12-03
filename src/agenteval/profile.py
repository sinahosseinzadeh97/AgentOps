"""Pure, deterministic repository profiling that never executes repository code."""

import json
import re
import shlex
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

PROFILER_VERSION = 1
MAX_READ_BYTES = 1_048_576
DEFAULT_CANDIDATE_LIMIT = 50
MIN_FIX_SCORE = 3
SMALL_COMMIT_FILES = 5
VENDORED_DIRECTORIES = frozenset(
    {
        "node_modules",
        "vendor",
        "third_party",
        ".venv",
        "venv",
        "dist",
        "build",
        ".git",
        "__pycache__",
        ".tox",
        "target",
    }
)
LANGUAGES = {
    "py": "Python",
    "ts": "TypeScript",
    "tsx": "TypeScript",
    "js": "JavaScript",
    "jsx": "JavaScript",
    "mjs": "JavaScript",
    "cjs": "JavaScript",
    "go": "Go",
    "rs": "Rust",
    "java": "Java",
    "kt": "Kotlin",
    "rb": "Ruby",
    "php": "PHP",
    "cs": "C#",
    "c": "C",
    "h": "C",
    "cpp": "C++",
    "cc": "C++",
    "hpp": "C++",
    "swift": "Swift",
    "sh": "Shell",
    "sql": "SQL",
    "html": "HTML",
    "css": "CSS",
}
DEPENDENCY_FILES = (
    ("uv", r"uv\.lock"),
    ("poetry", r"poetry\.lock"),
    ("pipenv", r"Pipfile(?:\.lock)?"),
    ("pip", r"requirements(?:-.*)?\.txt"),
    ("setuptools", r"setup\.(?:py|cfg)"),
    ("pyproject", r"pyproject\.toml"),
    ("npm", r"package-lock\.json"),
    ("pnpm", r"pnpm-lock\.yaml"),
    ("yarn", r"yarn\.lock"),
    ("bun", r"bun\.lockb?"),
    ("go-modules", r"go\.mod"),
    ("cargo", r"Cargo\.toml"),
    ("bundler", r"Gemfile"),
    ("composer", r"composer\.json"),
    ("maven", r"pom\.xml"),
    ("gradle", r"build\.gradle(?:\.kts)?"),
)
FRAMEWORK_FILES = (
    ("pytest", r"pytest\.ini"),
    ("pytest", r"conftest\.py"),
    ("jest", r"jest\.config\..+"),
    ("vitest", r"vitest\.config\..+"),
    ("mocha", r"\.mocharc\..+"),
    ("playwright", r"playwright\.config\..+"),
    ("go-test", r".*_test\.go"),
    ("cargo-test", r"Cargo\.toml"),
    ("rspec", r"\.rspec"),
)
JS_FRAMEWORKS = {"jest": "jest", "vitest": "vitest", "mocha": "mocha", "@playwright/test": "playwright"}
DEPENDENCY_SECTIONS = ("dependencies", "devDependencies")
RUNNER_LOCKS = (("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock"), ("bun", "bun.lock"), ("bun", "bun.lockb"))
SCRIPT_CATEGORIES = {"build": "build", "lint": "lint", "test": "test", "typecheck": "lint"}
MAKE_CATEGORIES = {
    "build": "build",
    "lint": "lint",
    "check": "lint",
    "format": "lint",
    "fmt": "lint",
    "test": "test",
    "tests": "test",
}
PROJECT_COMMANDS = (("ruff", "lint", "ruff check ."), ("pytest.ini_options", "test", "pytest"))
ROOT_COMMANDS = {
    "go.mod": {"build": "go build ./...", "lint": "go vet ./...", "test": "go test ./..."},
    "Cargo.toml": {"build": "cargo build", "lint": "cargo clippy", "test": "cargo test"},
}
INSTRUCTION_NAMES = frozenset({"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".windsurfrules"})
ROOT_INSTRUCTION = ".github/copilot-instructions.md"
CI_PATH = re.compile(r"(?:\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|\.circleci/config\.yml)")
PYTHON_TEST = re.compile(r"(?:test_.*|.*_test)\.py")
REQUIREMENTS = re.compile(r"requirements.*\.txt")
JUNIT_FILE = re.compile(r"pom\.xml|build\.gradle.*")
UNITTEST_IMPORT = re.compile(r"^[ \t]*(?:import unittest\b|from unittest\b)", re.MULTILINE)
PYTEST_WORD = re.compile(r"\bpytest\b")
MAKE_TARGET = re.compile(r"^([A-Za-z0-9_.-]+)\s*:", re.MULTILINE)
INLINE_CODE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
DOCUMENTED_COMMAND = re.compile(
    r"^(python3? -m (unittest|pytest)\b|pytest\b|npm (test|run \S+)|pnpm \S+|yarn \S+|make \S+|"
    r"go (test|build|vet)\b|cargo (test|build|clippy)\b|uv run \S+|tox\b|ruff \S+)"
)
# A documented line is reported as a command only if it is one command: no chaining, substitution or redirection.
SHELL_SYNTAX = re.compile(r"[;&|`$<>(){}\\]")
DOCUMENTED_CATEGORIES = (
    ("test", ("test", "pytest", "tox")),
    ("lint", ("lint", "ruff", "vet", "clippy", "format", "typecheck")),
    ("build", ("build",)),
)
TEST_DIRECTORIES = frozenset({"tests", "test", "__tests__", "spec"})
TEST_FILE = re.compile(r"(?:test_.*\.py|.*_test\.(?:py|go)|.*\.test\.[jt]sx?|.*\.spec\.[jt]s|.*Test\.java)")
FIX_WORD = re.compile(
    r"\b(?:fix|fixes|fixed|bug|regression|correct|repair|wrong|broken|crash)\b", re.IGNORECASE
)
SCORE_RULES = (
    (3, "fix keyword"),
    (2, "adds or modifies tests"),
    (1, "adds new tests"),
    (1, "changes at most 5 files"),
)
TEST_CHANGE_STATUSES = frozenset({"A", "M"})


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    parents: tuple[str, ...]
    date: str
    subject: str
    body: str
    files: tuple[tuple[str, str], ...]


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _vendored(path: str) -> bool:
    return bool(VENDORED_DIRECTORIES.intersection(path.split("/")[:-1]))


def _language(path: str) -> str | None:
    return LANGUAGES.get(_basename(path).rsplit(".", 1)[-1].lower()) if "." in _basename(path) else None


def _instruction(path: str) -> bool:
    return _basename(path) in INSTRUCTION_NAMES or path == ROOT_INSTRUCTION or "/.cursor/rules/" in f"/{path}"


class _Contents:
    def __init__(self, sizes: Mapping[str, int], read: Callable[[str], bytes | None]) -> None:
        self.sizes = sizes
        self.read = read
        self.cache: dict[str, str] = {}

    def __call__(self, path: str) -> str:
        if path not in self.cache:
            data = self.read(path) if path in self.sizes and self.sizes[path] <= MAX_READ_BYTES else None
            text = data.decode("utf-8", errors="replace") if data is not None else ""
            self.cache[path] = "" if "\ufffd" in text else text
        return self.cache[path]


def _document(text: str, parser: Callable[[str], Any]) -> dict[str, Any] | None:
    try:
        value = parser(text)
    except (ValueError, RecursionError, OverflowError):
        return None
    return value if isinstance(value, dict) else None


def _table(document: dict[str, Any], dotted: str) -> bool:
    value = document
    for key in dotted.split("."):
        value = value.get(key)
        if not isinstance(value, dict):
            return False
    return True


def _languages(paths: Sequence[str], sizes: Mapping[str, int]) -> list[dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for path in paths:
        if name := _language(path):
            entry = totals.setdefault(name, {"name": name, "files": 0, "bytes": 0})
            entry["files"] += 1
            entry["bytes"] += sizes[path]
    return sorted(totals.values(), key=lambda entry: (-entry["bytes"], entry["name"]))


def _named_evidence(paths: Sequence[str], rules: Sequence[tuple[str, str]]) -> dict[str, str]:
    evidence: dict[str, str] = {}
    for name, pattern in rules:
        for path in paths:
            if re.fullmatch(pattern, _basename(path)):
                evidence.setdefault(name, path)
                break
    return evidence


def _entries(evidence: Mapping[str, str]) -> list[dict[str, str]]:
    return [{"name": name, "evidence": evidence[name]} for name in sorted(evidence)]


def _frameworks(paths: Sequence[str], text: _Contents) -> list[dict[str, str]]:
    evidence = _named_evidence(paths, FRAMEWORK_FILES)
    if "pytest" not in evidence and (pytest := _pytest_evidence(paths, text)):
        evidence["pytest"] = pytest
    evidence.update(_js_frameworks(paths, text))
    for path in paths:
        if (
            "unittest" not in evidence
            and PYTHON_TEST.fullmatch(_basename(path))
            and UNITTEST_IMPORT.search(text(path))
        ):
            evidence["unittest"] = f"{path}: imports unittest"
        if "junit" not in evidence and JUNIT_FILE.fullmatch(_basename(path)) and "junit" in text(path):
            evidence["junit"] = f"{path}: contains junit"
    return _entries(evidence)


def _pytest_evidence(paths: Sequence[str], text: _Contents) -> str | None:
    projects: dict[str, dict[str, Any] | None] = {}
    for path in paths:
        if _basename(path) == "pyproject.toml":
            project = _document(text(path), tomllib.loads)
            projects[path] = project
            if project is not None and _table(project, "tool.pytest.ini_options"):
                return f"{path}: [tool.pytest.ini_options]"
    for path in paths:
        if (
            (path in projects and projects[path] is not None) or REQUIREMENTS.fullmatch(_basename(path))
        ) and PYTEST_WORD.search(text(path)):
            return f"{path}: contains pytest"
    return None


def _js_frameworks(paths: Sequence[str], text: _Contents) -> dict[str, str]:
    evidence: dict[str, str] = {}
    for path in paths:
        if _basename(path) != "package.json":
            continue
        package = _document(text(path), json.loads) or {}
        for section in DEPENDENCY_SECTIONS:
            dependencies = package.get(section)
            if isinstance(dependencies, dict):
                for dependency, name in JS_FRAMEWORKS.items():
                    if dependency in dependencies:
                        evidence.setdefault(name, f"{path}: {section}.{dependency}")
    return evidence


def _documented(text: str) -> list[str]:
    commands: list[str] = []
    fence = ""
    for line in text.splitlines():
        marker = FENCE.match(line)
        if marker:
            token, suffix = marker.groups()
            if not fence:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not suffix.strip():
                fence = ""
            continue
        snippets = [line] if fence else INLINE_CODE.findall(line)
        for snippet in snippets:
            command = snippet.strip().removeprefix("$ ")
            if DOCUMENTED_COMMAND.match(command) and not SHELL_SYNTAX.search(command):
                commands.append(command)
    return commands


def _commands(paths: Sequence[str], text: _Contents) -> dict[str, list[dict[str, str]]]:
    commands: dict[str, dict[str, str]] = {"build": {}, "lint": {}, "test": {}}
    known = frozenset(paths)  # membership is asked once per package file: a list would make that quadratic
    for path in paths:
        if _basename(path) != "package.json":
            continue
        scripts = (_document(text(path), json.loads) or {}).get("scripts", {})
        if not isinstance(scripts, dict):
            continue
        directory = path.removesuffix("package.json")
        runner = next((name for name, lock in RUNNER_LOCKS if directory + lock in known), "npm")
        prefix = f"cd {shlex.quote(directory[:-1])} && " if directory else ""
        for script, category in SCRIPT_CATEGORIES.items():
            if script in scripts and isinstance(scripts[script], str):
                commands[category].setdefault(f"{prefix}{runner} run {script}", f"{path}: scripts.{script}")
    if "Makefile" in known:
        for target in MAKE_TARGET.findall(text("Makefile")):
            if category := MAKE_CATEGORIES.get(target):
                commands[category].setdefault(f"make {target}", f"Makefile: target {target}")
    if "pyproject.toml" in known:
        project = _document(text("pyproject.toml"), tomllib.loads) or {}
        for table, category, command in PROJECT_COMMANDS:
            if _table(project, f"tool.{table}"):
                commands[category].setdefault(command, f"pyproject.toml: [tool.{table}]")
    for path, categories in ROOT_COMMANDS.items():
        if path in known:
            for category, command in categories.items():
                commands[category].setdefault(command, path)
    for path in paths:
        if path != "README.md" and not _instruction(path):
            continue
        for command in _documented(text(path)):
            for category, words in DOCUMENTED_CATEGORIES:
                if any(word in command for word in words):
                    commands[category].setdefault(command, f"{path}: documented")
                    break
    return {
        category: [{"command": command, "evidence": items[command]} for command in sorted(items)]
        for category, items in commands.items()
    }


def profile_tree(sizes: Mapping[str, int], read: Callable[[str], bytes | None]) -> dict[str, Any]:
    """Describe supplied tree facts, reading only bounded blobs needed for content evidence."""
    paths = sorted(path for path in sizes if not _vendored(path))
    text = _Contents(sizes, read)
    return {
        "profiler_version": PROFILER_VERSION,
        "file_count": len(sizes),
        "languages": _languages(paths, sizes),
        "dependency_managers": _entries(_named_evidence(paths, DEPENDENCY_FILES)),
        "test_frameworks": _frameworks(paths, text),
        "commands": _commands(paths, text),
        "instruction_files": [{"path": path, "bytes": sizes[path]} for path in paths if _instruction(path)],
        "ci": [path for path in paths if CI_PATH.fullmatch(path)],
    }


def _test_file(path: str) -> bool:
    return bool(TEST_DIRECTORIES.intersection(path.split("/")[:-1]) or TEST_FILE.fullmatch(_basename(path)))


def _candidate(commit: CommitInfo) -> dict[str, Any] | None:
    if len(commit.parents) != 1:
        return None
    files = [(status, path) for status, path in commit.files if not _vendored(path)]
    source_files = sorted({path for _, path in files if not _test_file(path) and _language(path)})
    if not source_files:
        return None
    tests = [(status, path) for status, path in files if _test_file(path)]
    signals = (
        bool(FIX_WORD.search(f"{commit.subject}\n{commit.body}")),
        any(status in TEST_CHANGE_STATUSES for status, _ in tests),
        any(status == "A" for status, _ in tests),
        len(commit.files) <= SMALL_COMMIT_FILES,
    )
    awarded = [rule for signal, rule in zip(signals, SCORE_RULES) if signal]
    score = sum(points for points, _ in awarded)
    if score < MIN_FIX_SCORE:
        return None
    return {
        "sha": commit.sha,
        "date": commit.date,
        "subject": commit.subject,
        "score": score,
        "reasons": [reason for _, reason in awarded],
        "source_files": source_files,
        "test_files": sorted({path for _, path in tests}),
    }


def fix_candidates(
    commits: Sequence[CommitInfo], limit: int = DEFAULT_CANDIDATE_LIMIT
) -> list[dict[str, Any]]:
    """Rank single-parent bug-fix candidates without parsing dates or mutating commit facts."""
    candidates = [candidate for commit in commits if (candidate := _candidate(commit)) is not None]
    candidates.sort(key=lambda item: item["sha"])
    candidates.sort(key=lambda item: item["date"], reverse=True)
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates[: max(0, limit)]
