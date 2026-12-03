"""Repository import and profile: the original is only read, nothing of it is run, and the result is repeatable."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from agenteval import repos
from agenteval.builder import build_demo_repo
from agenteval.config import REPO_ROOT, get_settings
from agenteval.repos import RepoError, classify, clone_command, import_repository, profile_repository

MARKER = "aes-code-was-executed"


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


@pytest.fixture
def ledgerly(tmp_path: Path) -> Path:
    return build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "source" / "ledgerly")


def _hostile(tmp_path: Path) -> tuple[Path, Path]:
    """A repository whose hooks, git configuration and files all try to leave a marker when run."""
    marker = tmp_path / MARKER
    repo = tmp_path / "hostile"
    repo.mkdir()
    run = f"#!/bin/sh\ntouch {marker}\n"
    (repo / "setup.py").write_text(f"open({str(marker)!r}, 'w')\n")
    (repo / "conftest.py").write_text(f"open({str(marker)!r}, 'w')\n")
    (repo / "Makefile").write_text(f"test:\n\ttouch {marker}\n")
    (repo / "package.json").write_text(
        json.dumps({"scripts": {"test": f"touch {marker}", "preinstall": f"touch {marker}"}})
    )
    (repo / ".gitattributes").write_text("* filter=evil diff=evil\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fix: everything"], check=True)
    for hook in ("pre-commit", "post-checkout", "post-merge", "pre-push", "post-update", "pre-auto-gc"):
        path = repo / ".git/hooks" / hook
        path.write_text(run)
        path.chmod(0o755)
    for key, value in (
        ("core.fsmonitor", f"touch {marker}"),
        ("core.pager", f"touch {marker}"),
        ("filter.evil.clean", f"touch {marker}"),
        ("filter.evil.smudge", f"touch {marker}"),
        ("diff.evil.textconv", f"touch {marker}"),
        ("uploadpack.packObjectsHook", f"touch {marker}"),
    ):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    return repo, marker


def test_importing_copies_the_repository_into_the_store_and_leaves_the_original_untouched(
    session: Session, ledgerly: Path
) -> None:
    before = _tree_digest(ledgerly)
    repository = import_repository(session, str(ledgerly), None, get_settings())
    store = Path(repository.store_path)
    assert store.is_dir() and store.is_relative_to(get_settings().repo_store)
    assert (repository.name, repository.source_kind) == ("ledgerly", "local")
    assert repository.head_commit == "da37b46a1c49e4d8e24b8a4b223339d84ece4fd6"
    assert repository.default_branch == "main"
    assert _tree_digest(ledgerly) == before
    shared = [p for p in store.rglob("*") if p.is_file() and p.stat().st_nlink > 1]
    assert shared == []  # a real copy: no file is hard-linked to the original


def test_nothing_in_a_hostile_repository_runs_during_import_or_profiling(
    session: Session, tmp_path: Path
) -> None:
    repo, marker = _hostile(tmp_path)
    repository = import_repository(session, str(repo), None, get_settings())
    profile = profile_repository(session, repository)
    assert not marker.exists()
    assert profile is not None and profile.profile["file_count"] == 5
    assert not list(Path(repository.store_path).glob("hooks/*"))  # the copy has no hooks at all


@pytest.mark.parametrize(
    "source",
    [
        "ext::sh -c 'touch /tmp/aes-pwned'",
        "--upload-pack=touch /tmp/aes-pwned",
        "-c core.sshCommand=evil",
        "file:///etc",
        "git@github.com:owner/name.git",
        "ssh://git@github.com/owner/name",
        "http://github.com/owner/name",
        "https://github.com.evil.example/owner/name",
        "https://evil.example/owner/name",
        "https://github.com/owner/name/tree/main/../../..",
        "https://user:secret@github.com/owner/name",
        "",
    ],
)
def test_a_source_that_is_not_a_local_folder_or_a_github_address_is_refused(source: str) -> None:
    with pytest.raises(RepoError):
        classify(source)


def test_a_local_path_must_be_a_git_repository(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    (tmp_path / "file.txt").write_text("x")
    for source in (tmp_path / "plain", tmp_path / "file.txt", tmp_path / "missing"):
        with pytest.raises(RepoError, match="git repository"):
            classify(str(source))


def test_a_github_address_is_cloned_as_a_mirror_over_https_only() -> None:
    kind, location = classify("https://github.com/relai-ai/agent-eval-loop.git")
    assert (kind, location) == ("github", "https://github.com/relai-ai/agent-eval-loop.git")
    command, environment = clone_command(location, Path("/tmp/destination"))
    assert command[:3] == ["git", "clone", "--mirror"]
    assert command[-3:] == [
        "--",
        location,
        "/tmp/destination",
    ]  # after `--`, nothing can be read as an option
    assert environment["GIT_ALLOW_PROTOCOL"] == "file:https"
    assert environment["GIT_TERMINAL_PROMPT"] == "0"
    assert not any(name.endswith(("TOKEN", "KEY", "PASSWORD")) for name in environment)


def test_a_name_is_taken_once_and_must_be_a_slug(session: Session, ledgerly: Path) -> None:
    import_repository(session, str(ledgerly), None, get_settings())
    with pytest.raises(RepoError, match="already"):
        import_repository(session, str(ledgerly), None, get_settings())
    with pytest.raises(RepoError, match="lowercase"):
        import_repository(session, str(ledgerly), "../escape", get_settings())
    assert import_repository(session, str(ledgerly), "ledgerly-2", get_settings()).name == "ledgerly-2"


def test_the_profile_describes_the_repository_from_its_files_alone(session: Session, ledgerly: Path) -> None:
    repository = import_repository(session, str(ledgerly), None, get_settings())
    stored = profile_repository(session, repository)
    assert stored is not None and stored.commit_id == repository.head_commit
    profile = stored.profile
    assert [language["name"] for language in profile["languages"]] == ["Python"]
    assert [entry["name"] for entry in profile["dependency_managers"]] == ["pyproject"]
    assert [entry["name"] for entry in profile["test_frameworks"]] == ["unittest"]
    assert {"command": "python3 -m unittest discover -s tests -t .", "evidence": "AGENTS.md: documented"} in (
        profile["commands"]["test"]
    )
    assert [entry["path"] for entry in profile["instruction_files"]] == ["AGENTS.md"]


def test_fix_candidates_come_from_history_and_name_real_fix_commits(session: Session, ledgerly: Path) -> None:
    repository = import_repository(session, str(ledgerly), None, get_settings())
    stored = profile_repository(session, repository)
    assert stored is not None
    by_sha = {candidate["sha"]: candidate for candidate in stored.fix_candidates}
    quoting = by_sha["da37b46a1c49e4d8e24b8a4b223339d84ece4fd6"]
    assert quoting["source_files"] == ["ledgerly/export.py"]
    assert quoting["test_files"] == ["tests/test_export_quoting.py"]
    assert (
        "f8e08bfbae90fe913e1aefa7c041a1b2d8db9544" in by_sha
    )  # the tax-rounding fix the first task was built from
    assert (
        "06bac667477da050e2e2536cf36e827ff33ee5fb" not in by_sha
    )  # the root commit has no parent to diff against


def test_profiling_is_repeatable_and_recorded_once_per_commit(
    session: Session, ledgerly: Path, tmp_path: Path
) -> None:
    first = import_repository(session, str(ledgerly), "one", get_settings())
    copy = build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "again" / "ledgerly")
    second = import_repository(session, str(copy), "two", get_settings())
    one, two = profile_repository(session, first), profile_repository(session, second)
    assert one is not None and two is not None
    assert json.dumps(one.profile, sort_keys=True) == json.dumps(two.profile, sort_keys=True)
    assert one.fix_candidates == two.fix_candidates
    assert profile_repository(session, first) is one  # the stored row, not a second one


def test_a_repository_without_commits_imports_and_has_nothing_to_profile(
    session: Session, tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    repository = import_repository(session, str(empty), None, get_settings())
    assert repository.head_commit is None
    assert profile_repository(session, repository) is None


def _commit(repo: Path, message: str, name: str = "f.py") -> str:
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    (repo / name).write_text(message)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", message], check=True)
    return subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_a_failure_after_the_copy_leaves_no_mirror_behind_and_the_name_stays_free(
    session: Session, ledgerly: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> dict:
        raise RepoError("the profile could not be computed")

    monkeypatch.setattr(repos, "profile_tree", broken)
    with pytest.raises(RepoError, match="could not be computed"):
        import_repository(session, str(ledgerly), None, get_settings())
    session.rollback()
    assert not (get_settings().repo_store / "ledgerly.git").exists()
    monkeypatch.undo()
    assert import_repository(session, str(ledgerly), None, get_settings()).name == "ledgerly"


def test_a_source_that_borrows_another_folder_s_objects_becomes_a_copy_that_stands_alone(
    session: Session, tmp_path: Path
) -> None:
    lender = tmp_path / "lender"
    subprocess.run(["git", "init", "-q", "-b", "main", str(lender)], check=True)
    head = _commit(lender, "first")
    borrower = tmp_path / "borrower"
    subprocess.run(["git", "clone", "-q", "--shared", str(lender), str(borrower)], check=True)
    assert (borrower / ".git/objects/info/alternates").is_file()

    repository = import_repository(session, str(borrower), None, get_settings())
    store = Path(repository.store_path)
    assert not (store / "objects/info/alternates").exists()
    lender.rename(tmp_path / "gone")  # the mirror must not need the folder its source borrowed from
    fsck = subprocess.run(
        ["git", "-C", str(store), "fsck", "--connectivity-only"], capture_output=True, check=False
    )
    assert fsck.returncode == 0 and repository.head_commit == head


def test_replacement_refs_do_not_change_what_a_commit_is(session: Session, tmp_path: Path) -> None:
    repo = tmp_path / "replaced"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    decoy = _commit(repo, "decoy subject")
    real = _commit(repo, "real subject")
    subprocess.run(["git", "-C", str(repo), "replace", real, decoy], check=True)
    repository = import_repository(session, str(repo), None, get_settings())
    history = repos._history(Path(repository.store_path), real)
    assert [commit.subject for commit in history] == ["real subject", "decoy subject"]


def test_a_commit_message_cannot_forge_a_record_in_the_history(session: Session, tmp_path: Path) -> None:
    repo = tmp_path / "forged"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    first = _commit(repo, "first")
    fake = "a" * 40
    second = _commit(repo, f"second\n\nbody\x1e{fake}\x1f{first}\x1f2030-01-01\x1ffix: forged\x1f\x1f")
    repository = import_repository(session, str(repo), None, get_settings())
    shas = [commit.sha for commit in repos._history(Path(repository.store_path), second)]
    assert fake not in shas and set(shas) <= {first, second}


def test_profiling_reads_a_bounded_number_of_files_however_many_the_repository_has(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "many"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for number in range(repos.MAX_PROFILE_READS + 150):
        (repo / f"pkg{number}").mkdir()
        (repo / f"pkg{number}/package.json").write_text('{"scripts": {"test": "x"}}')
    _commit(repo, "many packages")
    reads: list[str] = []
    real = repos._git

    def counting(store: Path, *args: str, check: bool = True) -> bytes | None:
        if args[:2] == ("cat-file", "blob"):
            reads.append(args[2])
        return real(store, *args, check=check)

    monkeypatch.setattr(repos, "_git", counting)
    import_repository(session, str(repo), None, get_settings())
    assert 0 < len(reads) <= repos.MAX_PROFILE_READS
