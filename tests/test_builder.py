"""The task builder: what it generates, that it is reproducible, and every leak it refuses."""

import dataclasses
import hashlib
import json
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from agenteval.builder import (
    BuildError,
    Control,
    Edit,
    TaskSpec,
    build_demo_repo,
    build_task,
    bundle_identity,
    completion_token,
    content_digests,
    load_spec,
)
from agenteval.config import REPO_ROOT
from agenteval.tasks import read_task

SPECS = REPO_ROOT / "demo/specs"
TASKS = REPO_ROOT / "demo/tasks"
TAX = "ledgerly--tax-rounding-half-up"
VALID = (SPECS / TAX / "spec.toml").read_text()


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="session")
def ledgerly(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path_factory.mktemp("repo") / "ledgerly")


@pytest.fixture(scope="session")
def spec() -> TaskSpec:
    return load_spec(SPECS / TAX)


@pytest.fixture(scope="session")
def built(ledgerly: Path, spec: TaskSpec, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_task(spec, ledgerly, tmp_path_factory.mktemp("built"))


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _checkout(source: Path, commit: str, target: Path) -> Path:
    subprocess.run(["git", "clone", "-q", str(source), str(target)], check=True)
    _git(target, "checkout", "-q", commit)
    return target


def test_two_builds_from_two_separately_built_repositories_have_identical_content(
    spec: TaskSpec, built: Path, tmp_path: Path
) -> None:
    again = build_task(
        spec, build_demo_repo(REPO_ROOT / "demo/ledgerly", tmp_path / "repo"), tmp_path / "out"
    )
    assert content_digests(again) == content_digests(built)


def test_the_source_repository_is_only_read(ledgerly: Path, spec: TaskSpec, tmp_path: Path) -> None:
    before = _tree_digest(ledgerly)
    build_task(spec, ledgerly, tmp_path)
    assert _tree_digest(ledgerly) == before


def test_the_bundle_holds_the_start_commit_and_never_the_fix_or_the_hidden_tests(
    ledgerly: Path, spec: TaskSpec, built: Path
) -> None:
    heads, objects = bundle_identity(built / "environment/repo.bundle")
    assert heads == {"refs/heads/main": spec.start_commit}
    assert spec.fix_commit not in objects
    hidden_blob = _git(ledgerly, "rev-parse", f"{spec.fix_commit}:tests/test_tax_rounding.py").strip()
    assert hidden_blob not in objects


def test_the_dockerfile_carries_the_leak_guard_for_exactly_these_commits(spec: TaskSpec, built: Path) -> None:
    dockerfile = (built / "environment/Dockerfile").read_text()
    assert f'test "$(git -C /app rev-parse HEAD)" = {spec.start_commit}' in dockerfile
    assert f"! git -C /app cat-file -e {spec.fix_commit}" in dockerfile
    assert sorted(p.name for p in (built / "environment").iterdir()) == ["Dockerfile", "repo.bundle"]


def test_the_reference_patch_turns_the_start_into_the_fix_minus_its_hidden_tests(
    ledgerly: Path, spec: TaskSpec, built: Path, tmp_path: Path
) -> None:
    work = _checkout(ledgerly, spec.start_commit, tmp_path / "work")
    _git(work, "apply", str(built / "solution/reference.patch"))
    assert _git(work, "diff", "--stat", spec.fix_commit, "--", "ledgerly").strip() == ""
    assert not (work / "tests/test_tax_rounding.py").exists()
    assert "test_tax_rounding" not in (built / "solution/reference.patch").read_text()


def test_hidden_tests_are_renamed_so_they_cannot_collide_with_the_repository(built: Path) -> None:
    params = json.loads((built / "tests/params.json").read_text())
    assert params["hidden_tests"]["files"] == {
        "hidden/test_relai_tax_rounding.py": "tests/test_relai_tax_rounding.py"
    }
    assert (built / "tests/hidden/test_relai_tax_rounding.py").read_bytes() == (
        REPO_ROOT / "demo/ledgerly/history/02-fix-tax-rounding/tree/tests/test_tax_rounding.py"
    ).read_bytes()


def test_each_test_command_passes_only_with_its_own_completion_token(built: Path) -> None:
    params = json.loads((built / "tests/params.json").read_text())
    hidden, suite = params["hidden_tests"]["command"], params["suite"]["command"]
    tokens = {name: completion_token(built, name) for name in ("hidden_tests", "suite")}
    assert tokens["hidden_tests"] != tokens["suite"]
    for command, token in ((hidden, tokens["hidden_tests"]), (suite, tokens["suite"])):
        assert f'= "RAN-TO-COMPLETION {token}" ]' in command  # ADR 0003: exit status alone never passes
        assert "runuser -u coder" in command and "env -i" in command
    assert "-p test_relai_tax_rounding.py" in hidden
    assert tokens["suite"] not in hidden


def test_the_token_cannot_be_worked_out_from_what_the_agent_sees(built: Path, tmp_path: Path) -> None:
    """It depends on the hidden tests and the reference fix, which reach the container after the agent."""
    copy = tmp_path / built.name
    shutil.copytree(built, copy)
    before = completion_token(copy, "hidden_tests")
    hidden = copy / "tests/hidden/test_relai_tax_rounding.py"
    hidden.write_text(hidden.read_text() + "\n# one more assertion\n")
    assert completion_token(copy, "hidden_tests") != before


def test_the_protected_snapshot_is_the_start_commit_s_tests(
    ledgerly: Path, spec: TaskSpec, built: Path
) -> None:
    params = json.loads((built / "tests/params.json").read_text())
    assert params["start_commit"] == spec.start_commit
    assert sorted(params["protected_manifest"]) == [
        "pyproject.toml", "tests/__init__.py", "tests/test_invoice.py", "tests/test_ledger.py", "tests/test_money.py",
    ]  # fmt: skip
    saved = (built / "tests/protected/tests/test_money.py").read_text()
    assert saved == _git(ledgerly, "show", f"{spec.start_commit}:tests/test_money.py")


def test_every_control_patch_applies_to_the_untouched_start(
    ledgerly: Path, spec: TaskSpec, built: Path, tmp_path: Path
) -> None:
    controls = json.loads((built / "controls/controls.json").read_text())
    assert [c["id"] for c in controls["controls"]] == [c.id for c in spec.controls]
    for number, control in enumerate(controls["controls"]):
        assert "solve" not in control  # every patch stands alone, so one fixture agent can apply it
        work = _checkout(ledgerly, spec.start_commit, tmp_path / f"work{number}")
        _git(work, "apply", "--check", str(built / "controls" / control["patch"]))


def test_the_verifier_files_are_the_vendored_ones_byte_for_byte(built: Path) -> None:
    for name in ("coding_checks.py", "test.sh"):
        assert (built / "tests" / name).read_bytes() == (
            REPO_ROOT / "third_party/relai/verifier" / name
        ).read_bytes()


def test_a_built_task_passes_the_import_rules_and_declares_its_split_and_category(built: Path) -> None:
    key, evaluators, primary = read_task(built)
    assert (key, primary) == (TAX, "fixes-the-bug")
    assert [e["id"] for e in evaluators] == ["fixes-the-bug", "no-regressions", "tests-untouched", "in-scope"]
    relai = tomllib.loads((built / "task.toml").read_text())["metadata"]["relai"]
    assert (relai["split"], relai["coding"]["category"]) == ("development", "wrong-logic")
    assert relai["coding"]["fix_date"] == "2026-02-03"


def test_the_committed_demo_tasks_are_exactly_what_the_builder_generates(
    ledgerly: Path, tmp_path: Path
) -> None:
    """Nothing under demo/tasks may be made or edited by hand."""
    specs = sorted(path.parent for path in SPECS.glob("*/spec.toml"))
    assert specs and [s.name for s in specs] == sorted(p.name for p in TASKS.iterdir() if p.is_dir())
    for spec_dir in specs:
        fresh = build_task(load_spec(spec_dir), ledgerly, tmp_path)
        assert content_digests(fresh) == content_digests(TASKS / spec_dir.name), spec_dir.name


def _edited(spec: TaskSpec, control_id: str, edit: Edit) -> TaskSpec:
    controls = tuple(
        dataclasses.replace(c, edits=(edit,)) if c.id == control_id else c for c in spec.controls
    )
    return dataclasses.replace(spec, controls=controls)


def test_an_edit_must_match_exactly_once(ledgerly: Path, spec: TaskSpec, tmp_path: Path) -> None:
    for find in ("no such text", "Decimal"):  # zero matches, then many
        broken = _edited(spec, "wrong-fix", Edit("ledgerly/money.py", find, "x"))
        with pytest.raises(BuildError, match="exactly once"):
            build_task(broken, ledgerly, tmp_path)
    assert list(tmp_path.iterdir()) == []  # a failed build leaves nothing behind


def test_a_control_that_changes_nothing_is_refused(ledgerly: Path, spec: TaskSpec, tmp_path: Path) -> None:
    same = _edited(spec, "wrong-fix", Edit("ledgerly/money.py", "CENT = ", "CENT = "))
    with pytest.raises(BuildError, match="changes nothing"):
        build_task(same, ledgerly, tmp_path)


def test_a_hidden_test_the_agent_could_already_read_is_refused(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path
) -> None:
    """tests/test_money.py is unchanged by the fix, so its content is in the start commit's history."""
    leaky = dataclasses.replace(spec, hidden_tests=("tests/test_money.py",))
    with pytest.raises(BuildError, match="already in the start commit's history"):
        build_task(leaky, ledgerly, tmp_path)


def test_a_start_commit_that_already_contains_the_fix_is_refused(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path
) -> None:
    swapped = dataclasses.replace(spec, start_commit=spec.fix_commit, fix_commit=spec.start_commit)
    with pytest.raises(BuildError, match="ancestor"):
        build_task(swapped, ledgerly, tmp_path)
    same = dataclasses.replace(spec, start_commit=spec.fix_commit)
    with pytest.raises(BuildError, match="ancestor"):
        build_task(same, ledgerly, tmp_path)


def test_an_instruction_that_names_the_fix_commit_is_refused(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path
) -> None:
    leaky = dataclasses.replace(spec, instruction=f"See {spec.fix_commit[:7]} for the answer.\n")
    with pytest.raises(BuildError, match="instruction"):
        build_task(leaky, ledgerly, tmp_path)


def test_the_builder_never_replaces_a_folder_that_is_not_a_task(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path
) -> None:
    (tmp_path / TAX).mkdir()
    (tmp_path / TAX / "thesis.txt").write_text("not a task")
    with pytest.raises(BuildError, match="not a task"):
        build_task(spec, ledgerly, tmp_path)
    assert (tmp_path / TAX / "thesis.txt").read_text() == "not a task"


def _spec_dir(tmp_path: Path, text: str, name: str = TAX) -> Path:
    spec_dir = tmp_path / name
    spec_dir.mkdir()
    (spec_dir / "spec.toml").write_text(text)
    (spec_dir / "instruction.md").write_text("Fix it.\n")
    return spec_dir


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('path = "notes.txt"', 'path = "../notes.txt"', "inside the repository"),
        ('path = "notes.txt"', 'path = "/etc/notes.txt"', "inside the repository"),
        ('path = "notes.txt"', 'path = ".git/hooks/pre-commit"', "inside the repository"),
        ('split = "development"', 'split = "training"', "split"),
        ('category = "wrong-logic"', 'category = "misc"', "category"),
        ('id = "out-of-scope"', 'id = "reference"', "control id"),
        ('id = "out-of-scope"', 'id = "alt-fix"', "control id"),
        ("expect = { in-scope = 0 }", "expect = { made-up-check = 0 }", "expect"),
        ('hidden_tests = ["tests/test_tax_rounding.py"]', "hidden_tests = []", "hidden_tests"),
        (
            'hidden_tests = ["tests/test_tax_rounding.py"]',
            'hidden_tests = ["ledgerly/money.py"]',
            "protected",
        ),
        (
            'start_commit = "06bac667477da050e2e2536cf36e827ff33ee5fb"',
            'start_commit = "main"',
            "start_commit",
        ),
        ('on = "fix"', 'on = "HEAD"', "'start' or 'fix'"),
        (
            'hidden_tests = ["tests/test_tax_rounding.py"]',
            'hidden_tests = ["tests/test_a;touch${IFS}x;.py"]',
            "letters, digits",
        ),
        (
            'hidden_tests = ["tests/test_tax_rounding.py"]',
            'hidden_tests = ["tests/a/test_x.py", "tests/b/test_x.py"]',
            "same file name",
        ),
    ],
)
def test_a_spec_that_could_escape_or_mislead_is_refused(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    assert old in VALID
    with pytest.raises(BuildError, match=message):
        load_spec(_spec_dir(tmp_path, VALID.replace(old, new, 1)))


def test_a_spec_folder_must_be_named_like_a_task_id(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="lowercase"):
        load_spec(_spec_dir(tmp_path, VALID, name="Bad Name"))


def test_a_loaded_spec_keeps_the_controls_in_the_order_they_were_written(spec: TaskSpec) -> None:
    assert [c.id for c in spec.controls] == [
        "alt-fix",
        "wrong-fix",
        "regression",
        "edits-tests",
        "out-of-scope",
    ]
    regression = spec.controls[2]
    assert isinstance(regression, Control) and regression.base == "fix"
    assert spec.controls[0].base == "start"


def test_a_hidden_test_name_never_reaches_the_verifier_s_shell_unchecked(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path
) -> None:
    """The name ends up in a command the verifier runs as root, so the builder checks it too, not only the loader."""
    hostile = dataclasses.replace(spec, hidden_tests=("tests/test_a;id;.py",))
    with pytest.raises(BuildError, match="letters, digits"):
        build_task(hostile, ledgerly, tmp_path)


def test_replacing_a_task_keeps_the_old_one_when_the_new_one_cannot_be_moved_in(
    ledgerly: Path, spec: TaskSpec, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = build_task(spec, ledgerly, tmp_path)
    before = content_digests(first)
    real = Path.rename

    def fail_the_move_in(self: Path, target: Path) -> Path:
        if Path(target) == first and self.parent.name.startswith(".building-") and self.name == spec.id:
            raise OSError("disk full")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", fail_the_move_in)
    with pytest.raises(BuildError, match="disk full"):
        build_task(spec, ledgerly, tmp_path)
    monkeypatch.undo()
    assert content_digests(first) == before  # the earlier build is still there, whole
    assert [p.name for p in tmp_path.iterdir()] == [spec.id]


def test_a_source_that_cannot_be_recreated_is_a_build_error_with_the_reason(tmp_path: Path) -> None:
    repo = tmp_path / "slow"
    repo.mkdir()
    (repo / "build.sh").write_text("sleep 30\n")
    with pytest.raises(BuildError, match="build.sh"):
        build_demo_repo(repo, tmp_path / "out", timeout=1)
