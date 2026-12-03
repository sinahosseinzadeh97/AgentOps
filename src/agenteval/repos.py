"""Imports git repositories read-only and profiles them without running anything they contain.

A repository is copied into the managed store as a bare mirror: no working tree, no hooks,
no inherited git configuration. The original is only read. Every later question about it
(its files, their contents, its history) is answered by git plumbing on that mirror, so no
build script, test, hook, filter or configured command of the repository ever executes.

Only two kinds of source are accepted: a local folder that is a git repository, and a
public `https://github.com/<owner>/<name>` address. Anything else is refused before git
sees it, because a git "URL" can also name a command to run (`ext::...`) or pass as an option.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval.config import Settings
from agenteval.models import RepoProfile, Repository
from agenteval.profile import MAX_READ_BYTES, PROFILER_VERSION, CommitInfo, fix_candidates, profile_tree

GITHUB_URL = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
CLONE_TIMEOUT_SECONDS = 900
GIT_TIMEOUT_SECONDS = 120
HISTORY_LIMIT = 2000  # the newest commits are enough to suggest fix candidates
MAX_PROFILE_READS = 500  # files a profile may open; a repository cannot make profiling arbitrarily slow
COMMIT_ID = re.compile(r"[0-9a-f]{40}")
ALTERNATES = "objects/info/alternates"
# Field and record separators git is told to print: they cannot occur in a commit id or a date.
RECORD, FIELD = "\x1e", "\x1f"
LOG_FORMAT = f"--format={RECORD}%H{FIELD}%P{FIELD}%cI{FIELD}%s{FIELD}%b{FIELD}"


class RepoError(ValueError):
    """The repository cannot be imported or read, with the reason. `code` is stable for programs."""

    def __init__(self, message: str, code: str = "repository_refused") -> None:
        super().__init__(message)
        self.code = code


def _environment() -> dict[str, str]:
    """No host or user git configuration, no prompt, and only the two transports that are allowed."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "file:https",
        "GIT_NO_REPLACE_OBJECTS": "1",  # refs/replace/* must not change what a commit id means
        "LC_ALL": "C",
    }


def _git(repo: Path, *args: str, check: bool = True) -> bytes | None:
    """One read-only plumbing command on a mirror. None when it fails and `check` is off."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            env=_environment(),
            check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise RepoError(f"git {args[0]} could not run: {problem}") from problem
    if done.returncode != 0:
        if check:
            raise RepoError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()[-300:]}")
        return None
    return done.stdout


def classify(source: str) -> tuple[str, str]:
    """(kind, location) for an acceptable source: a local git folder or a public GitHub https address."""
    if GITHUB_URL.fullmatch(source.removesuffix("/")):
        return "github", source.removesuffix("/")
    if (
        not source
        or "://" in source
        or source.startswith("-")
        or "::" in source
        or "@" in source.split("/")[0]
    ):
        raise RepoError("only a local folder or an https://github.com/<owner>/<name> address can be imported")
    path = Path(source).expanduser().resolve()
    if not path.is_dir() or _git(path, "rev-parse", "--git-dir", check=False) is None:
        raise RepoError(f"{path} is not a git repository")
    return "local", str(path)


def clone_command(location: str, destination: Path) -> tuple[list[str], dict[str, str]]:
    """The argument vector and environment for one import. Never a shell string."""
    command = [
        "git", "clone", "--mirror", "--no-hardlinks", "--quiet", "--template=",
        "-c", "core.hooksPath=/dev/null", "--", location, str(destination),
    ]  # fmt: skip
    return command, _environment()


def _clone(location: str, store: Path) -> None:
    """Clone to a staging folder and rename, so a failed import leaves nothing at the final path."""
    store.parent.mkdir(parents=True, exist_ok=True)
    staging = store.parent / f".staging-{uuid.uuid4().hex}"
    command, environment = clone_command(location, staging)
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=environment,
            check=False,
            timeout=CLONE_TIMEOUT_SECONDS,
        )
        if done.returncode != 0:
            raise RepoError(f"the repository could not be cloned: {done.stderr.strip()[-300:]}")
        if (staging / ALTERNATES).exists():
            # The source borrows objects from another folder, and a clone inherits that. Copy them in,
            # so the mirror is a snapshot that neither depends on nor reads anything outside the store.
            _git(staging, "repack", "-a", "-d", "-q")
            (staging / ALTERNATES).unlink()
        staging.rename(store)
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise RepoError(f"the repository could not be cloned: {problem}") from problem
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def import_repository(session: Session, source: str, name: str | None, settings: Settings) -> Repository:
    """Mirror a repository into the store and record it. The name is its identity and is taken once."""
    kind, location = classify(source)
    name = name or location.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git").lower()
    if not NAME_RE.fullmatch(name):
        raise RepoError(
            f"{name!r}: a repository name is a lowercase slug of letters, digits, '.', '_' and '-'"
        )
    store = settings.repo_store / f"{name}.git"
    if session.scalar(select(Repository.id).where(Repository.name == name)):
        raise RepoError(f"a repository named {name!r} is already imported", code="name_taken")
    if store.exists():
        raise RepoError(
            f"{store} exists but no repository named {name!r} is recorded: an earlier import was cut "
            "short. Remove that folder, or import under another name",
            code="name_taken",
        )
    _clone(location, store)
    try:
        head = _git(store, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", check=False)
        branch = _git(store, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
        repository = Repository(
            name=name,
            source_kind=kind,
            source=location,
            store_path=str(store),
            head_commit=head.decode().strip() if head else None,
            default_branch=branch.decode().strip() if branch else None,
        )
        session.add(repository)
        session.flush()
        profile_repository(session, repository)  # part of importing: a mirror nobody can describe is no use
    except BaseException:
        # Nothing is recorded, so nothing may be left in the store: the name must stay free.
        shutil.rmtree(store, ignore_errors=True)
        raise
    return repository


def _blobs(repo: Path, commit: str) -> dict[str, tuple[str, int]]:
    """path -> (object id, size) for every file of a commit. Submodule entries are not files."""
    listed = _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit) or b""
    blobs = {}
    for entry in listed.split(b"\0"):
        meta, _, path = entry.partition(b"\t")
        fields = meta.split()
        if len(fields) == 4 and fields[1] == b"blob" and fields[3].isdigit():
            blobs[path.decode(errors="replace")] = (fields[2].decode(), int(fields[3]))
    return blobs


def _history(repo: Path, commit: str) -> list[CommitInfo]:
    """The newest commits with the files each one changed. A record that does not parse is skipped."""
    raw = _git(
        repo, "log", "-n", str(HISTORY_LIMIT), "--no-renames", "--name-status", "-z", LOG_FORMAT, commit
    )
    commits = []
    for record in (raw or b"").decode(errors="replace").split(RECORD)[1:]:
        fields = record.split(FIELD)
        if len(fields) != 6:
            continue
        sha, parents, date, subject, body, changed = fields
        if not COMMIT_ID.fullmatch(sha) or not all(COMMIT_ID.fullmatch(parent) for parent in parents.split()):
            continue  # a commit message can hold the separator bytes; a made-up record has no real commit id
        tokens = changed.strip("\0\n").split("\0")
        files = tuple(zip(tokens[0::2], tokens[1::2], strict=False))
        commits.append(CommitInfo(sha, tuple(parents.split()), date, subject, body, files))
    return commits


def profile_repository(session: Session, repository: Repository) -> RepoProfile | None:
    """The stored profile of the repository's head commit, computed once. None when it has no commit."""
    commit = repository.head_commit
    if commit is None:
        return None
    key = (repository.id, commit, PROFILER_VERSION)
    existing = session.get(RepoProfile, key)
    if existing:
        return existing
    store = Path(repository.store_path)
    blobs = _blobs(store, commit)

    opened: list[str] = []

    def read(path: str) -> bytes | None:
        object_id, size = blobs[path]
        if size > MAX_READ_BYTES or len(opened) >= MAX_PROFILE_READS:
            return None  # unavailable to the profiler, which treats it as carrying no evidence
        opened.append(path)
        return _git(store, "cat-file", "blob", object_id, check=False)

    profile = RepoProfile(
        repository_id=repository.id,
        commit_id=commit,
        profiler_version=PROFILER_VERSION,
        profile=profile_tree({path: size for path, (_, size) in blobs.items()}, read),
        fix_candidates=fix_candidates(_history(store, commit)),
    )
    session.add(profile)
    session.flush()
    return profile
