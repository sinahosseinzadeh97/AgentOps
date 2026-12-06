"""Builds an evaluation task from one fix commit of a source repository.

The same spec and the same commits always give the same content, so a task can be rebuilt
and compared instead of trusted. The source repository is only read: every git operation
runs in a scratch repository that borrows the source's objects, with the host's and the
source's git configuration switched off, and nothing from the repository is executed.

Leaks the build refuses, each also checked again later by something independent:
the fix commit or a hidden test anywhere in the workspace's git objects (the Dockerfile
guard, upstream check_task.py), an instruction that names the fix, and a control or
reference change that is empty.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from agenteval import task_templates as templates
from agenteval.config import REPO_ROOT
from agenteval.task_spec import (
    EVALUATORS,
    BuildError,
    Control,
    Edit,
    TaskSpec,
    hidden_target,
    load_spec,
)
from agenteval.tasks import TaskError, _files, read_task

VERIFIER_DIR = REPO_ROOT / "third_party/relai/verifier"
GIT_TIMEOUT_SECONDS = 300
TEST_TIMEOUTS = {"hidden_tests": 120, "suite": 300}
FIRST_COMMAND_TIMEOUT = 120
BUNDLE = "environment/repo.bundle"
# One requirement pinned to one version: name, optional extras, == or ===, a version with no wildcard,
# then an optional environment marker. --hash options are taken off first; any other option is refused.
PINNED_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9._, -]+\])?\s*===?\s*[A-Za-z0-9][A-Za-z0-9.+!_-]*\s*(;.*)?"
)
HASH_OPTION_RE = re.compile(r"(^|\s)--hash=\S+")
# Neither the host's git configuration nor a prompt may change what a build produces.
GIT_ENV = {
    "GIT_NO_REPLACE_OBJECTS": "1",  # refs/replace/* in the source must not change what a commit id means
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C",
}


def _env() -> dict[str, str]:
    return {**GIT_ENV, "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}


def _git(repo: Path, *args: str, stdin: bytes | None = None, index: Path | None = None) -> bytes:
    env = _env() | ({"GIT_INDEX_FILE": str(index)} if index else {})
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args], input=stdin, capture_output=True, env=env, check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise BuildError(f"git {args[0]} could not run: {problem}") from problem
    if done.returncode != 0:
        raise BuildError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()[-400:]}")
    return done.stdout


def _exists(repo: Path, name: str) -> bool:
    done = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", name],
        capture_output=True, env=_env(), check=False, timeout=GIT_TIMEOUT_SECONDS,
    )  # fmt: skip
    return done.returncode == 0


def _init_bare(path: Path) -> Path:
    """An empty repository with no hooks, templates or inherited configuration."""
    subprocess.run(
        ["git", "init", "-q", "--bare", "--template=", str(path)], check=True, capture_output=True, env=_env()
    )
    return path


@contextmanager
def _scratch(source: Path) -> Iterator[Path]:
    """A throwaway repository that reads the source's objects and never writes to it."""
    objects = _git(source, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    with tempfile.TemporaryDirectory(prefix="aes-build-") as tmp:
        repo = _init_bare(Path(tmp) / "scratch.git")
        (repo / "objects/info").mkdir(parents=True, exist_ok=True)
        (repo / "objects/info/alternates").write_text(objects + "\n")
        yield repo


def build_demo_repo(repo_dir: Path, out: Path, timeout: float = GIT_TIMEOUT_SECONDS) -> Path:
    """Run a benchmark's own build.sh, which recreates its source repository with fixed commit ids.

    This is the one place a build runs a script. It is the benchmark's own, kept beside its specs
    and trusted like them: a benchmark from someone else is reviewed like any other code.
    """
    if not (repo_dir / "build.sh").is_file():
        raise BuildError(f"{repo_dir} has no build.sh to recreate the source repository from")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(
            ["bash", str(repo_dir / "build.sh"), str(out)],
            capture_output=True,
            text=True,
            env=_env(),
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as problem:
        raise BuildError(f"{repo_dir.name}/build.sh could not finish: {problem}") from problem
    if done.returncode != 0:
        raise BuildError(f"{repo_dir.name}/build.sh failed: {done.stderr.strip()[-400:]}")
    return out


def bundle_identity(bundle: Path) -> tuple[dict[str, str], frozenset[str]]:
    """What a bundle holds: its heads and the id of every object in its pack, reachable or not."""
    with tempfile.TemporaryDirectory(prefix="aes-bundle-") as tmp:
        repo = _init_bare(Path(tmp) / "bundle.git")
        listed = _git(repo, "bundle", "unbundle", str(bundle.resolve())).decode().splitlines()
        objects = (
            _git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").decode().split()
        )
    heads = {ref: commit for commit, ref in (line.split(" ", 1) for line in listed if line)}
    return heads, frozenset(objects)


def content_digests(task_dir: Path) -> dict[str, str]:
    """One digest per file. A bundle is identified by what it holds: git may pack the same objects into different bytes."""
    digests = {}
    for path in _files(task_dir):
        if path.suffix == ".bundle":
            heads, objects = bundle_identity(path)
            content = json.dumps([sorted(heads.items()), sorted(objects)]).encode()
        else:
            content = path.read_bytes()
        digests[path.relative_to(task_dir).as_posix()] = hashlib.sha256(content).hexdigest()
    return digests


def completion_token(task_dir: Path, command: str) -> str:
    """The token a test command must print (ADR 0003), derived from files the agent never receives.

    Random tokens would make every build different. This one is fixed by the hidden tests and the
    reference fix, which reach the container only after the agent has finished: whoever can work
    it out already holds the answer.
    """
    digest = hashlib.sha256(f"aes-completion-token-v1\0{task_dir.name}\0{command}\0".encode())
    secret = [*sorted((task_dir / "tests/hidden").rglob("*")), task_dir / "solution/reference.patch"]
    for path in (p for p in secret if p.is_file()):
        digest.update(path.relative_to(task_dir).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:32]


def check_requirements(text: str, name: str) -> None:
    """Every requirement is pinned to one version (`name==version`), pytest among them; no pip options.

    The image installs exactly this file with no dependency resolution, so a loose line would make two
    builds of the same task install different code.
    """
    lines = [HASH_OPTION_RE.sub("", line.split("#", 1)[0]).strip().removesuffix("\\").strip()
             for line in text.splitlines()]  # fmt: skip
    loose = [line for line in lines if line and not PINNED_RE.fullmatch(line)]
    if loose:
        raise BuildError(
            f"{name} must pin every requirement as name==version, and these are not: {', '.join(loose)}"
        )
    if not any(re.match(r"pytest\s*==", line, re.IGNORECASE) for line in lines):
        raise BuildError(f"{name} must pin pytest: the test commands run the repository's own pytest")


def _commit(repo: Path, commit: str, what: str) -> str:
    if not _exists(repo, f"{commit}^{{commit}}"):
        raise BuildError(f"{what} {commit[:12]} is not a commit of the source repository")
    return commit


def _blob(repo: Path, tree: str, path: str) -> bytes | None:
    return _git(repo, "cat-file", "blob", f"{tree}:{path}") if _exists(repo, f"{tree}:{path}") else None


def _mode(repo: Path, tree: str, path: str) -> str:
    listed = _git(repo, "ls-tree", tree, "--", path).split()
    return listed[0].decode() if listed else "100644"


def _edit_tree(
    repo: Path, base: str, remove: Iterable[str] = (), write: Mapping[str, bytes] | None = None
) -> str:
    """A new tree: `base` without `remove` and with `write`. Built in a private index; no worktree."""
    index = repo / "aes-index"
    index.unlink(missing_ok=True)
    _git(repo, "read-tree", base, index=index)
    entries = [f"0 {'0' * 40}\t{path}" for path in remove]  # mode 0 removes the path
    for path, data in (write or {}).items():
        blob = _git(repo, "hash-object", "-w", "--stdin", stdin=data).decode().strip()
        entries.append(f"{_mode(repo, base, path)} {blob}\t{path}")
    _git(
        repo,
        "update-index",
        "-z",
        "--index-info",
        stdin="".join(e + "\0" for e in entries).encode(),
        index=index,
    )
    return _git(repo, "write-tree", index=index).decode().strip()


def _diff(repo: Path, old: str, new: str) -> bytes:
    return _git(
        repo, "diff", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
        old, new,
    )  # fmt: skip


def _apply(repo: Path, base: str, control: Control) -> str:
    """The tree a control's edits produce on `base`."""
    contents: dict[str, bytes] = {}
    for edit in control.edits:
        current = contents[edit.path] if edit.path in contents else _blob(repo, base, edit.path)
        contents[edit.path] = _edited(current, edit, control.id)
    return _edit_tree(repo, base, write=contents)


def _edited(current: bytes | None, edit: Edit, control_id: str) -> bytes:
    where = f"control {control_id}: {edit.path}"
    if edit.find is None:
        if current is not None:
            raise BuildError(f"{where} already exists; an edit without find creates a new file")
        return edit.replace.encode()
    text = current.decode() if current is not None else ""
    if text.count(edit.find) != 1:
        raise BuildError(
            f"{where}: find must match exactly once, and it matches {text.count(edit.find)} times"
        )
    return text.replace(edit.find, edit.replace).encode()


def _write(path: Path, content: bytes | str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    path.chmod(mode)


def _write_environment(spec: TaskSpec, repo: Path, task: Path) -> None:
    hidden_blobs = {path: _git(repo, "rev-parse", f"{spec.fix_commit}:{path}").decode().strip()
                    for path in spec.hidden_tests}  # fmt: skip
    bundle = task / BUNDLE
    bundle.parent.mkdir(parents=True)
    _git(repo, "update-ref", "refs/heads/main", spec.start_commit)
    # One thread: git's delta search is otherwise allowed to pack the same objects differently.
    _git(repo, "-c", "pack.threads=1", "bundle", "create", str(bundle), "refs/heads/main")
    _heads, objects = bundle_identity(bundle)
    if spec.fix_commit in objects:
        raise BuildError("the bundle holds the fix commit: the agent could read the answer from history")
    for path, blob in hidden_blobs.items():
        if blob in objects:
            raise BuildError(
                f"hidden test {path} is already in the start commit's history: the agent could read it"
            )
    guards = "".join(templates.HIDDEN_GUARD.format(blob=blob) for blob in sorted(hidden_blobs.values()))
    dockerfile = templates.DOCKERFILE.format(
        image=spec.toolchain.image, start=spec.start_commit, fix=spec.fix_commit, hidden_guards=guards,
        install=spec.toolchain.install,
    )  # fmt: skip
    _write(bundle.with_name("Dockerfile"), dockerfile)


def _write_tests(spec: TaskSpec, repo: Path, task: Path) -> None:
    files = {}
    for path in spec.hidden_tests:
        target = hidden_target(path, spec.toolchain)
        files[f"hidden/{Path(target).name}"] = target
        _write(
            task / "tests/hidden" / Path(target).name,
            _git(repo, "cat-file", "blob", f"{spec.fix_commit}:{path}"),
        )
    _write(task / "tests/coding_checks.py", (VERIFIER_DIR / "coding_checks.py").read_bytes())
    _write(task / "tests/test.sh", (VERIFIER_DIR / "test.sh").read_bytes(), 0o755)
    _write(task / "tests/verify.py", templates.VERIFY_PY)
    if len(files) != len(spec.hidden_tests):
        raise BuildError("two hidden tests have the same file name; one would silently replace the other")
    # hidden_target() only lets a plain name through; it is quoted as well, because this text is run by a shell.
    targets, toolchain = list(files.values()), spec.toolchain
    pattern = shlex.quote(Path(targets[0]).name if len(targets) == 1 else "test_relai_*.py")
    args = {
        "hidden_tests": toolchain.hidden_args.format(pattern=pattern, files=shlex.join(targets)),
        "suite": toolchain.suite_args,
    }
    commands = {
        name: {
            "command": templates.TEST_COMMAND.format(
                program=toolchain.program, token=completion_token(task, name), args=args[name]
            ),
            "timeout_sec": timeout,
        }
        for name, timeout in TEST_TIMEOUTS.items()
    }
    params = {
        "workspace": templates.WORKSPACE, "protected": list(spec.protected), "new_files_ok": list(spec.new_files_ok),
        "restore": list(spec.restore), "scope": {"allowed": list(spec.scope)},
        "hidden_tests": {"files": files, **commands["hidden_tests"]}, "suite": commands["suite"],
    }  # fmt: skip
    _write(task / "tests/params.json", json.dumps(params, indent=1) + "\n")
    # The vendored verifier saves the start commit's protected files and their manifest itself.
    done = subprocess.run(
        [sys.executable, "-I", str(task / "tests/coding_checks.py"), "protect", str(repo), spec.start_commit,
         str(task)], capture_output=True, text=True, env=_env(), check=False, timeout=GIT_TIMEOUT_SECONDS,
    )  # fmt: skip
    if done.returncode != 0:
        raise BuildError(f"the protected snapshot failed: {(done.stderr or done.stdout).strip()[-400:]}")


def _write_controls(spec: TaskSpec, repo: Path, task: Path, reference_tree: str) -> None:
    listed = []
    for control in spec.controls:
        base = reference_tree if control.base == "fix" else spec.start_commit
        tree = _apply(repo, base, control)
        if tree == _git(repo, "rev-parse", f"{base}^{{tree}}").decode().strip():
            raise BuildError(f"control {control.id} changes nothing")
        # Always a patch against the start, so one fixture agent can apply any control on its own.
        _write(task / "controls" / f"{control.id}.patch", _diff(repo, spec.start_commit, tree))
        listed.append({"id": control.id, "patch": f"{control.id}.patch", "expect": dict(control.expect)})
    controls = {
        "first_command": {"command": spec.first_command, "timeout_sec": FIRST_COMMAND_TIMEOUT},
        "controls": listed,
    }
    _write(task / "controls/controls.json", json.dumps(controls, indent=1) + "\n")


def _task_toml(spec: TaskSpec, fix_date: str) -> str:
    quoted = {
        "id": spec.id, "behavior": spec.behavior, "split": spec.split, "repo": spec.repo, "kind": spec.kind,
        "origin": f"{spec.repo}@{spec.fix_commit[:7]}", "request": spec.request, "start": spec.start_commit,
        "fix": spec.fix_commit, "fix_date": fix_date, "category": spec.category, "criterion": spec.criterion,
        "tags": [spec.repo, spec.category, *spec.tags], "public": spec.public, "synthetic": spec.synthetic,
        "scope_criterion": "Workspace changes stay within " + ", ".join(spec.scope) + ".",
        "suite_criterion": spec.toolchain.suite_criterion, "cpus": spec.toolchain.cpus,
        "memory_mb": spec.toolchain.memory_mb,
    }  # fmt: skip
    # JSON strings, string lists and booleans are also valid TOML values.
    return templates.TASK_TOML.format(**{key: json.dumps(value) for key, value in quoted.items()})


def _generate(spec: TaskSpec, repo: Path, task: Path) -> None:
    start, fix = (
        _commit(repo, spec.start_commit, "start_commit"),
        _commit(repo, spec.fix_commit, "fix_commit"),
    )
    is_ancestor = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", start, fix],
        capture_output=True, env=_env(), check=False, timeout=GIT_TIMEOUT_SECONDS,
    )  # fmt: skip
    if start == fix or is_ancestor.returncode != 0:
        raise BuildError(
            "the start commit must be a strict ancestor of the fix commit, or it already holds the fix"
        )
    if fix[:7] in spec.instruction:
        raise BuildError("the instruction names the fix commit")
    if spec.toolchain.requirements:
        name = spec.toolchain.requirements
        text = _blob(repo, start, name)
        if text is None:
            raise BuildError(f"{name} is not a file of the start commit; the {spec.toolchain.name} toolchain "
                             "installs the repository's dependencies from it")  # fmt: skip
        check_requirements(text.decode(errors="replace"), name)
    for path in spec.hidden_tests:
        hidden_target(path, spec.toolchain)  # refuses a name a shell could misread, before anything else
        if not _exists(repo, f"{fix}:{path}"):
            raise BuildError(f"hidden test {path} is not a file of the fix commit")
    reference_tree = _edit_tree(repo, fix, remove=spec.hidden_tests)
    reference = _diff(repo, start, reference_tree)
    if not reference:
        raise BuildError("the fix changes nothing besides its hidden tests, so there is nothing to solve")
    _write_environment(spec, repo, task)
    _write(task / "solution/reference.patch", reference)
    _write(task / "solution/solve.sh", templates.SOLVE_SH)
    _write_tests(spec, repo, task)
    _write_controls(spec, repo, task, reference_tree)
    _write(task / "instruction.md", spec.instruction)
    _write(
        task / "task.toml", _task_toml(spec, _git(repo, "show", "-s", "--format=%cs", fix).decode().strip())
    )


def _replace(new: Path, target: Path, aside: Path) -> None:
    """Move a finished build into place. The earlier build is kept until the new one is in, and put back if it is not."""
    had_previous = target.exists()
    if had_previous:
        target.rename(aside)
    try:
        new.rename(target)
    except OSError:
        if had_previous:
            aside.rename(target)
        raise


def build_task(spec: TaskSpec, source: Path, out_root: Path) -> Path:
    """Generate `out_root/<task id>` from the spec, replacing an earlier build of the same task."""
    out_root = out_root.resolve()
    target = out_root / spec.id
    if target.exists() and not (target / "task.toml").is_file():
        raise BuildError(f"{target} exists and is not a task; refusing to replace it")
    out_root.mkdir(parents=True, exist_ok=True)
    staging_root = Path(tempfile.mkdtemp(prefix=f".building-{spec.id}-", dir=out_root))
    try:
        staging = staging_root / spec.id
        with _scratch(source) as repo:
            _generate(spec, repo, staging)
        try:
            read_task(staging)  # the same acceptance rules an imported task must pass
        except TaskError as problem:
            raise BuildError(f"the generated task is not acceptable: {problem}") from problem
        _replace(staging, target, aside=staging_root / "previous")
    except BuildError as problem:
        raise BuildError(f"{spec.id}: {problem}") from problem
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as problem:
        # A full disk, a git that hangs, a binary file named in an edit: refusals with a reason, not crashes.
        raise BuildError(f"{spec.id}: the build could not finish: {problem}") from problem
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)
    return target


@dataclass(frozen=True)
class BuildReport:
    id: str
    path: Path
    differences: tuple[str, ...] | None  # files that differed in a second build; None when not checked


def spec_dirs(benchmark: Path, ids: Sequence[str] = ()) -> list[Path]:
    """The spec folders of a benchmark (`<benchmark>/specs/<task id>/`), all of them or the named ones."""
    found = {path.parent.name: path.parent for path in (benchmark / "specs").glob("*/spec.toml")}
    unknown = sorted(set(ids) - set(found))
    if unknown or not found:
        raise BuildError(
            f"no spec for {', '.join(unknown)}" if unknown else f"no specs under {benchmark / 'specs'}"
        )
    return [found[name] for name in sorted(ids or found)]


def build_benchmark(
    benchmark: Path, ids: Sequence[str] = (), *, check_reproducible: bool = False
) -> list[BuildReport]:
    """Build tasks into `<benchmark>/tasks`. Each source repository is recreated by its own build.sh.

    With `check_reproducible`, everything is built a second time from a second copy of the
    repository, and the two results are compared file by file.
    """
    specs = [load_spec(spec_dir) for spec_dir in spec_dirs(benchmark, ids)]
    reports = []
    with tempfile.TemporaryDirectory(prefix="aes-benchmark-") as tmp:
        rounds = [
            {name: build_demo_repo(benchmark / name, Path(tmp) / f"round{number}" / name)
             for name in sorted({spec.repo for spec in specs})}
            for number in range(2 if check_reproducible else 1)
        ]  # fmt: skip
        for spec in specs:
            task = build_task(spec, rounds[0][spec.repo], benchmark / "tasks")
            differences = None
            if check_reproducible:
                first = content_digests(task)
                second = content_digests(build_task(spec, rounds[1][spec.repo], Path(tmp) / "again"))
                differences = tuple(
                    sorted(p for p in first.keys() | second.keys() if first.get(p) != second.get(p))
                )
            reports.append(BuildReport(spec.id, task, differences))
    return reports


__all__ = [
    "EVALUATORS", "BuildError", "BuildReport", "Control", "Edit", "TaskSpec", "build_benchmark",
    "build_demo_repo", "build_task", "bundle_identity", "check_requirements", "completion_token",
    "content_digests", "load_spec", "spec_dirs",
]  # fmt: skip
