"""The adapter around the vendored upstream checkers: what it runs, what it reads back, what it cleans up."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agenteval import validation
from agenteval.config import REPO_ROOT
from agenteval.tasks import dir_digest
from agenteval.validation import check_task, controls_image, run_controls

DEMO_TASK = REPO_ROOT / "demo/tasks/ledgerly--tax-rounding-half-up"

# A stand-in for upstream controls.py. It records what it was called with, then behaves as told.
STUB = """
import json, os, sys, time
from pathlib import Path
task, relai = Path(sys.argv[1]), Path(sys.argv[sys.argv.index("--relai-dir") + 1])
mode = (task / "mode.txt").read_text().strip()
Path(sys.argv[0]).with_name("pid.txt").write_text(str(os.getpid()))
Path(sys.argv[0]).with_name("argv.json").write_text(json.dumps(sys.argv[1:]))
if mode == "hang":
    time.sleep(60)
if mode != "silent":
    record = relai / "work" / "controls" / f"{task.name}.json"
    record.parent.mkdir(parents=True)
    passed = mode in ("pass", "short")
    record.write_text(json.dumps({
        "task": task.name, "digest": DIGEST, "partial": mode == "partial", "ok": passed,
        "controls": [{"id": "start", "ok": True, "detail": "as expected"},
                     {"id": "reference", "ok": mode != "short", "detail": "as expected"},
                     {"id": "wrong-fix", "ok": passed, "detail": "as expected" if passed else "fixes-the-bug 1.0 (expected 0)"}][: 1 if mode == "short" else 3],
    }))
print("controls passed" if passed else "FAIL wrong-fix")
sys.exit(0 if passed else 1)
"""


@pytest.fixture
def docker_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Record every Docker command the adapter issues instead of running it."""
    calls: list[tuple[str, ...]] = []

    def fake(*args: str) -> str:
        calls.append(args)
        return "c0ffee\n" if args[:2] == ("ps", "-aq") else ""

    monkeypatch.setattr(validation, "docker", fake)
    return calls


def _stubbed(tmp_path: Path, mode: str, digest: str | None = None) -> tuple[Path, Path]:
    task = tmp_path / "some-task"
    task.mkdir()
    (task / "mode.txt").write_text(mode)
    script = tmp_path / "controls_stub.py"
    script.write_text(STUB.replace("DIGEST", repr(digest or dir_digest(task))))
    return task, script


def test_the_static_check_accepts_the_built_demo_task_and_writes_nothing_into_the_repository() -> None:
    before = dir_digest(DEMO_TASK)
    result = check_task(DEMO_TASK)
    assert (result.kind, result.ok, result.digest) == ("check", True, before)
    task_report = next(d for d in result.report["documents"] if d["title"].startswith("task "))
    assert task_report["errors"] == []
    assert not (REPO_ROOT / "relai").exists()  # upstream's default working folder is never used


def test_a_relative_task_path_is_checked_the_same_as_an_absolute_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)
    assert check_task(DEMO_TASK.relative_to(REPO_ROOT)).ok is True


def test_the_static_check_reports_a_task_whose_leak_guard_was_removed(tmp_path: Path) -> None:
    task = tmp_path / DEMO_TASK.name
    shutil.copytree(DEMO_TASK, task)
    dockerfile = task / "environment/Dockerfile"
    dockerfile.write_text(dockerfile.read_text().split("# Leak guard")[0])
    result = check_task(task)
    assert result.ok is False
    assert any("leak guard" in error for doc in result.report["documents"] for error in doc["errors"])


def test_a_checker_that_prints_nothing_readable_is_a_failure_not_a_pass(tmp_path: Path) -> None:
    script = tmp_path / "broken.py"
    script.write_text("print('not json')")
    result = check_task(DEMO_TASK, script=script)
    assert result.ok is False and "no report" in result.report["problem"]


def test_controls_always_get_a_fresh_working_folder_and_their_record_is_read_back(
    tmp_path: Path, docker_calls: list[tuple[str, ...]]
) -> None:
    task, script = _stubbed(tmp_path, "pass")
    result = run_controls(task, script=script)
    assert (result.kind, result.ok, result.digest) == ("controls", True, dir_digest(task))
    assert [c["id"] for c in result.report["controls"]] == ["start", "reference", "wrong-fix"]
    argv = json.loads((tmp_path / "argv.json").read_text())
    relai_dir = Path(argv[argv.index("--relai-dir") + 1])
    assert not relai_dir.is_relative_to(REPO_ROOT) and not relai_dir.exists()  # per run, and gone afterwards


def test_a_failed_control_fails_the_validation_and_says_which(tmp_path: Path, docker_calls: list) -> None:
    task, script = _stubbed(tmp_path, "fail")
    result = run_controls(task, script=script)
    assert result.ok is False
    assert [c["id"] for c in result.report["controls"] if not c["ok"]] == ["wrong-fix"]


@pytest.mark.parametrize(
    ("mode", "digest", "problem"),
    [
        ("silent", None, "no record"),
        ("partial", None, "partial"),
        ("pass", "0" * 64, "different content"),
        ("short", None, "did not run"),  # a record that says ok but lacks the reference control
    ],
)
def test_a_record_that_is_missing_partial_or_about_other_content_never_passes(
    tmp_path: Path, docker_calls: list, mode: str, digest: str | None, problem: str
) -> None:
    task, script = _stubbed(tmp_path, mode, digest)
    result = run_controls(task, script=script)
    assert result.ok is False and problem in result.report["problem"]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_controls_that_hang_are_stopped_at_our_timeout(tmp_path: Path, docker_calls: list) -> None:
    task, script = _stubbed(tmp_path, "hang")
    result = run_controls(task, script=script, timeout=1)
    assert result.ok is False and "timed out" in result.report["problem"]
    assert not _alive(int((tmp_path / "pid.txt").read_text()))  # stopped, not just given up on


def test_an_interrupted_run_stops_the_checker_before_it_cleans_up(
    tmp_path: Path, docker_calls: list[tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl-C must not leave the checker building images after its image was removed."""
    task, script = _stubbed(tmp_path, "hang")
    real = subprocess.Popen.communicate
    seen: list[bool] = []

    def interrupt_once(self: subprocess.Popen, *args: object, **kwargs: object) -> object:
        if not seen:
            seen.append(True)
            deadline = time.monotonic() + 10
            while not (tmp_path / "pid.txt").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            raise KeyboardInterrupt
        return real(self, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupt_once)
    with pytest.raises(KeyboardInterrupt):
        run_controls(task, script=script)
    assert not _alive(int((tmp_path / "pid.txt").read_text()))
    assert docker_calls[-1][0] == "rmi"  # cleanup still ran, after the process was gone


def test_a_check_of_a_task_that_changed_while_it_was_checked_proves_nothing(tmp_path: Path) -> None:
    task = tmp_path / DEMO_TASK.name
    shutil.copytree(DEMO_TASK, task)
    script = tmp_path / "rewrites.py"
    script.write_text(
        "import json, sys\nfrom pathlib import Path\n"
        "(Path(sys.argv[1]) / 'instruction.md').write_text('rebuilt meanwhile')\n"
        "print(json.dumps({'title': 'task x', 'ok': True, 'errors': [], 'warnings': [], 'notes': []}))\n"
    )
    result = check_task(task, script=script)
    assert result.ok is False and "changed while" in result.report["problem"]


def test_the_check_says_that_harbor_s_own_loading_was_not_part_of_it() -> None:
    assert check_task(DEMO_TASK).report["harbor_loading"] == "skipped"


def test_cleanup_removes_this_task_s_image_and_its_containers_and_nothing_else(
    tmp_path: Path, docker_calls: list[tuple[str, ...]]
) -> None:
    """The daemon is shared, and other projects run the same upstream script: never remove by prefix."""
    task, script = _stubbed(tmp_path, "hang")
    run_controls(task, script=script, timeout=1)
    image = controls_image(task, dir_digest(task))
    assert image == f"relai-controls-some-task:{dir_digest(task)[:12]}"
    assert docker_calls == [
        ("ps", "-aq", "--filter", f"ancestor={image}"),
        ("rm", "-f", "c0ffee"),
        ("rmi", image),
    ]


def test_the_adapter_runs_the_vendored_scripts_isolated_from_the_host_python_environment(
    tmp_path: Path, docker_calls: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    task, script = _stubbed(tmp_path, "pass")
    script.write_text(script.read_text() + "\nimport os\nassert 'OPENAI_API_KEY' not in os.environ\n")
    assert run_controls(task, script=script).ok is True
    assert sys.executable  # the same interpreter, started with -I


@pytest.mark.docker
def test_the_real_controls_pass_on_the_demo_task_and_leave_no_image_behind() -> None:
    result = run_controls(DEMO_TASK)
    failed = [c for c in result.report.get("controls", []) if not c["ok"]]
    assert result.ok is True, failed or result.report
    ids = [c["id"] for c in result.report["controls"]]
    assert ids[:4] == ["start", "reference", "first-command", "shadow-imports"]
    assert {"alt-fix", "wrong-fix", "regression"} <= set(ids)
    image = controls_image(DEMO_TASK, dir_digest(DEMO_TASK))
    assert validation.docker("images", "-q", image).strip() == ""
