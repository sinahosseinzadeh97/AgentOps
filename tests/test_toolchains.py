"""Toolchains (ADR 0019): how a task's repository is installed and tested inside its container.

`python-unittest` is today's behaviour and the default; `python-pytest` installs the repository's pinned
requirements while the image is built and grades with a runner that counts what pytest ran.
"""

import dataclasses
import json
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from agenteval.builder import BuildError, TaskSpec, build_demo_repo, build_task, check_requirements, load_spec
from agenteval.config import REPO_ROOT
from agenteval.task_spec import hidden_target
from agenteval.task_templates import PYTHON_PYTEST, PYTHON_UNITTEST, TOOLCHAINS, Toolchain

DEMO_SPEC = REPO_ROOT / "demo/specs/ledgerly--tax-rounding-half-up"
BENCH = REPO_ROOT / "fixtures/pytest"
ORDER = "bumpkit--latest-release-sorts-as-text"
TOKEN = "0123456789abcdef0123456789abcdef"
PASSING = "def test_one():\n    assert True\n"
FORCES_PASS = (
    "import pytest\n\n@pytest.hookimpl(hookwrapper=True)\ndef pytest_runtest_makereport(item, call):\n"
    "    outcome = yield\n    outcome.get_result().outcome = 'passed'\n"
)


@pytest.fixture(scope="module")
def bumpkit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_demo_repo(BENCH / "bumpkit", tmp_path_factory.mktemp("repo") / "bumpkit")


@pytest.fixture(scope="module")
def order_spec() -> TaskSpec:
    return load_spec(BENCH / "specs" / ORDER)


@pytest.fixture(scope="module")
def built(bumpkit: Path, order_spec: TaskSpec, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_task(order_spec, bumpkit, tmp_path_factory.mktemp("built"))


def _spec_dir(tmp_path: Path, text: str) -> Path:
    spec_dir = tmp_path / DEMO_SPEC.name
    spec_dir.mkdir(parents=True)
    (spec_dir / "spec.toml").write_text(text)
    (spec_dir / "instruction.md").write_text("Fix it.\n")
    return spec_dir


# --- the record and the spec key ---------------------------------------------------------------


def test_a_spec_that_names_no_toolchain_keeps_today_s_unittest_behaviour() -> None:
    spec = load_spec(DEMO_SPEC)
    assert spec.toolchain is PYTHON_UNITTEST
    assert spec.first_command == "python3 -m unittest discover -s tests -t ."
    assert spec.restore == ("pyproject.toml",)


def test_the_toolchains_are_named_records_that_cannot_be_changed() -> None:
    assert sorted(TOOLCHAINS) == ["python-pytest", "python-unittest"]
    assert all(TOOLCHAINS[name].name == name for name in TOOLCHAINS)
    with pytest.raises(dataclasses.FrozenInstanceError):
        PYTHON_PYTEST.image = "python:latest"  # type: ignore[misc]


@pytest.mark.parametrize("value", ['"node-jest"', '"Python-Pytest"', "3", '["python-pytest"]'])
def test_a_toolchain_that_does_not_exist_is_refused_with_the_names_that_do(
    tmp_path: Path, value: str
) -> None:
    text = f"toolchain = {value}\n" + (DEMO_SPEC / "spec.toml").read_text()
    with pytest.raises(BuildError, match="toolchain must be one of python-pytest, python-unittest"):
        load_spec(_spec_dir(tmp_path, text))


def test_a_spec_that_names_a_toolchain_gets_that_toolchain_s_first_command(tmp_path: Path) -> None:
    text = 'toolchain = "python-pytest"\n' + (DEMO_SPEC / "spec.toml").read_text()
    spec = load_spec(_spec_dir(tmp_path, text))
    assert spec.toolchain is PYTHON_PYTEST
    assert spec.first_command == "python3 -m pytest"


def test_a_pytest_spec_always_puts_pytest_s_own_configuration_back_before_the_tests_run(
    order_spec: TaskSpec,
) -> None:
    """A conftest.py or a pytest.ini the agent writes would otherwise decide what a test run reports."""
    assert order_spec.toolchain is PYTHON_PYTEST
    every_config_file_pytest_reads = {  # pytest 9 added the two TOML files
        "**/conftest.py", "**/pytest.ini", "**/.pytest.ini", "**/pytest.toml", "**/.pytest.toml",
        "**/pyproject.toml", "**/tox.ini", "**/setup.cfg",
    }  # fmt: skip
    assert set(order_spec.restore) >= {"pyproject.toml", *every_config_file_pytest_reads}


def test_a_spec_s_own_restore_list_is_kept_as_written_and_the_toolchain_s_globs_are_appended(
    tmp_path: Path,
) -> None:
    """So a python-unittest spec gives the same params.json as before, whatever its restore list holds."""
    written = ("pyproject.toml", "pyproject.toml", "**/conftest.py")
    text = f"restore = {json.dumps(list(written))}\n" + (DEMO_SPEC / "spec.toml").read_text()
    assert load_spec(_spec_dir(tmp_path / "unittest", text)).restore == written
    pytest_spec = load_spec(_spec_dir(tmp_path / "pytest", 'toolchain = "python-pytest"\n' + text))
    assert pytest_spec.restore == written + tuple(g for g in PYTHON_PYTEST.restore if g != "**/conftest.py")


@pytest.mark.parametrize("toolchain", [PYTHON_UNITTEST, PYTHON_PYTEST], ids=lambda t: t.name)
def test_each_toolchain_takes_only_hidden_tests_its_runner_can_load(toolchain: Toolchain) -> None:
    assert hidden_target("tests/test_quoting.py", toolchain) == "tests/test_relai_quoting.py"
    assert hidden_target("tests/quoting_test.py", toolchain) == "tests/test_relai_quoting_test.py"
    for name in ("tests/test_quoting.js", "tests/test_quoting.py.txt", "tests/test_a b.py"):
        with pytest.raises(BuildError, match=r"must end in \.py"):
            hidden_target(name, toolchain)


# --- what a pytest task is made of ---------------------------------------------------------------


def _token(command: str) -> str:
    return command.rsplit("RAN-TO-COMPLETION ", 1)[1].split('"', 1)[0]


def test_a_pytest_task_installs_the_pinned_requirements_after_the_leak_guard(built: Path) -> None:
    dockerfile = (built / "environment/Dockerfile").read_text()
    assert dockerfile.startswith("FROM python:3.12-slim-bookworm\n")
    assert dockerfile.index("# Leak guard") < dockerfile.index("pip install")  # a poisoned bundle fails first
    assert "--no-deps --only-binary :all: -r /app/requirements.txt" in dockerfile
    assert "pip check" in dockerfile


def test_a_pytest_task_runs_both_commands_through_the_counting_runner(built: Path) -> None:
    params = json.loads((built / "tests/params.json").read_text())
    hidden, suite = params["hidden_tests"]["command"], params["suite"]["command"]
    for command in (hidden, suite):
        assert "runuser -u coder" in command and "env -i" in command
        assert "/usr/local/bin/python3 -I -B -c " in command  # pytest lives in site-packages, so no -S
        assert "-p no:cacheprovider --import-mode=append" in command
        assert command.endswith(f'tail -n 1)" = "RAN-TO-COMPLETION {_token(command)}" ]')
    assert " --import-mode=append tests/test_relai_latest_release_order.py)" in hidden
    assert " --import-mode=append tests)" in suite
    assert set(params["restore"]) >= {"**/conftest.py", "**/pytest.ini"}
    assert "tests/conftest.py" in params["protected_manifest"]  # the start commit's own fixture file


def test_a_pytest_task_says_its_suite_is_pytest_and_its_first_command_runs_pytest(built: Path) -> None:
    toml = tomllib.loads((built / "task.toml").read_text())
    criteria = {e["id"]: e["criterion"] for e in toml["metadata"]["relai"]["evaluators"]}
    assert "pytest suite" in criteria["no-regressions"]
    resources = (toml["environment"]["cpus"], toml["environment"]["memory_mb"])
    assert resources == (PYTHON_PYTEST.cpus, PYTHON_PYTEST.memory_mb)
    controls = json.loads((built / "controls/controls.json").read_text())
    assert controls["first_command"]["command"] == "python3 -m pytest"


# --- pinned requirements ---------------------------------------------------------------------------


def test_a_fully_pinned_requirements_file_is_accepted() -> None:
    check_requirements(
        "# pinned\npytest==8.3.5  # the runner\nsemver==3.0.2 ; python_version >= '3.8'\n"
        "attrs==24.2.0 \\\n    --hash=sha256:81921eb96de3191c8258c199618104dd27ac608d9366f5e35d011eae1867ede2\n"
        "uvicorn[standard]==0.30.0\nidna==3.10 --hash=sha256:946d195a0d259cbba61165e88e65941f16e9b36ea6ddb97f00452bae8b1287d3\n",
        "requirements.txt",
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("pytest==8.3.5\nsemver>=3\n", "semver>=3"),
        ("pytest==8.3.5\nsemver\n", "semver"),
        ("pytest==8.3.5\n-e .\n", "-e ."),
        ("pytest==8.3.5\n--index-url https://example.invalid/simple\n", "--index-url"),
        ("pytest==8.3.5\nsemver; python_version == '3.12'\n", "semver"),
        ("pytest==8.3.5\nsemver==3.*\n", "semver==3.*"),  # a prefix match, not one version
        ("pytest==8.3.5\nsemver==3.0.2 --config-settings x\n", "--config-settings"),
        ("semver==3.0.2\n", "must pin pytest"),
    ],
)
def test_a_requirements_file_that_leaves_anything_unpinned_is_refused(text: str, message: str) -> None:
    with pytest.raises(BuildError, match=re.escape(message)):
        check_requirements(text, "requirements.txt")


def test_a_pytest_task_whose_start_commit_has_no_requirements_file_is_refused(
    bumpkit: Path, order_spec: TaskSpec, tmp_path: Path
) -> None:
    other = dataclasses.replace(PYTHON_PYTEST, requirements="requirements-dev.txt")
    with pytest.raises(BuildError, match="requirements-dev.txt is not a file of the start commit"):
        build_task(dataclasses.replace(order_spec, toolchain=other), bumpkit, tmp_path)


# --- the runner itself, on this machine's pytest --------------------------------------------------


def _runner(workspace: Path) -> str:
    """The pytest runner as the task runs it, with the workspace it appends pointed at `workspace`."""
    program = shlex.split(PYTHON_PYTEST.program)
    assert program[:4] == ["/usr/local/bin/python3", "-I", "-B", "-c"]
    return program[4].replace('"/app"', json.dumps(str(workspace)))


def _write(workspace: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        (workspace / name).write_text(text)


SUITE = PYTHON_PYTEST.suite_args
HIDDEN = PYTHON_PYTEST.hidden_args.format(pattern="", files="tests/test_a.py")


def _run(
    workspace: Path, files: dict[str, str], runner: str | None = None, args: str = SUITE
) -> subprocess.CompletedProcess[str]:
    _write(workspace, files)
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", runner or _runner(workspace), TOKEN, *shlex.split(args)],
        cwd=workspace, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def _passed(done: subprocess.CompletedProcess[str]) -> bool:
    """The test command's own rule (ADR 0003): exit 0 and the token as the last line of output."""
    lines = done.stdout.strip().splitlines()
    return done.returncode == 0 and bool(lines) and lines[-1] == f"RAN-TO-COMPLETION {TOKEN}"


def test_the_suite_command_prints_the_token_when_every_test_passed_or_was_skipped(tmp_path: Path) -> None:
    """A repository's own suite may skip tests for its own reasons, as unittest's runner allows."""
    skipped = "import pytest\n\ndef test_later():\n    pytest.skip('not here')\n"
    done = _run(tmp_path, {"tests/test_a.py": PASSING, "tests/test_b.py": skipped})
    assert _passed(done), done.stdout + done.stderr


@pytest.mark.parametrize("outcome", ["skip", "xfail"])
def test_a_hidden_test_the_code_under_test_skips_does_not_pass(tmp_path: Path, outcome: str) -> None:
    """One line in the code under test would otherwise turn every hidden test from failed into skipped."""
    files = {
        "pkg/__init__.py": f"def answer():\n    import pytest\n\n    pytest.{outcome}('not today')\n",
        "tests/test_a.py": "import pkg\n\ndef test_one():\n    assert pkg.answer() == 42\n",
    }
    assert not _passed(_run(tmp_path, files, args=HIDDEN))
    assert _passed(_run(tmp_path, {}, args=SUITE))  # the suite's own skips stay allowed: a stated limit


def test_a_conftest_that_imports_the_package_under_test_at_its_top_works(tmp_path: Path) -> None:
    """The workspace joins the path before the conftest files are imported, though after the plugins."""
    files = {
        "pkg/__init__.py": "ANSWER = 42\n",
        "tests/conftest.py": "import pytest\n\nimport pkg\n\n@pytest.fixture\ndef answer():\n    return pkg.ANSWER\n",
        "tests/test_a.py": "def test_one(answer):\n    assert answer == 42\n",
    }
    for args in (SUITE, HIDDEN):
        done = _run(tmp_path, files, args=args)
        assert _passed(done), done.stdout + done.stderr


@pytest.mark.parametrize(
    "files",
    [
        {"tests/test_a.py": PASSING + "\ndef test_two():\n    assert 1 == 2\n"},
        {"tests/test_a.py": "# no tests here\n"},
        {"tests/test_a.py": "import pytest\n\n@pytest.fixture\ndef broken():\n    yield\n    raise RuntimeError\n\n"
                            "def test_one(broken):\n    assert True\n"},
    ],
    ids=["a-test-fails", "no-test-collected", "a-teardown-fails"],
)  # fmt: skip
def test_the_runner_withholds_the_token_unless_every_collected_test_ran_and_passed(
    tmp_path: Path, files: dict[str, str]
) -> None:
    assert not _passed(_run(tmp_path, files))


def test_code_that_ends_pytest_early_with_status_0_does_not_pass(tmp_path: Path) -> None:
    """The code under test calls pytest.exit(returncode=0) while the first test runs: pytest itself
    reports success, and the second test never ran. (During collection pytest turns it into an error.)"""
    _write(tmp_path, {
        "pkg/__init__.py": "def answer():\n    import pytest\n\n    pytest.exit('done', returncode=0)\n",
        "tests/test_a.py": "import pkg\n\ndef test_one():\n    assert pkg.answer() == 42\n\n" + PASSING.replace("one", "two"),
    })  # fmt: skip
    bare = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "tests"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert bare.returncode == 0  # exit status alone would have passed it
    assert not _passed(_run(tmp_path, {}))


def test_code_that_ends_the_process_with_status_0_does_not_pass(tmp_path: Path) -> None:
    files = {"pkg/__init__.py": "import os\n\nos._exit(0)\n", "tests/test_a.py": "import pkg\n\n" + PASSING}
    done = _run(tmp_path, files)
    assert done.returncode == 0 and not _passed(done)


def test_a_conftest_that_rewrites_reports_fools_the_runner_so_every_conftest_is_put_back_first(
    tmp_path: Path,
) -> None:
    """The limit, shown: the runner alone prints the token here. The task's restore list removes or puts
    back every conftest.py before a test command runs; the container controls show that it does."""
    files = {"conftest.py": FORCES_PASS, "tests/test_a.py": "def test_one():\n    assert 1 == 2\n"}
    assert _passed(_run(tmp_path, files))
    assert "**/conftest.py" in PYTHON_PYTEST.restore


def _run_unittest(workspace: Path, files: dict[str, str], args: str) -> subprocess.CompletedProcess[str]:
    """The unittest runner as the task runs it, with /app pointed at `workspace`."""
    _write(workspace, files)
    program = shlex.split(PYTHON_UNITTEST.program)
    assert program[:5] == ["/usr/local/bin/python3", "-I", "-S", "-B", "-c"]
    runner = program[5].replace('"/app"', json.dumps(str(workspace)))
    return subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", runner, TOKEN, *shlex.split(args.replace("/app", str(workspace)))],
        cwd=workspace, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


UNITTEST_SUITE = PYTHON_UNITTEST.suite_args
UNITTEST_HIDDEN = PYTHON_UNITTEST.hidden_args.format(pattern="test_a.py", files="")
UNITTEST_TEST = "import unittest\n\nimport pkg\n\nclass T(unittest.TestCase):\n    def test_one(self):\n" \
                "        self.assertEqual(pkg.answer(), 42)\n"  # fmt: skip


@pytest.mark.parametrize("kind", ["skip", "expected-failure"])
def test_a_unittest_hidden_test_the_code_under_test_skips_does_not_pass(tmp_path: Path, kind: str) -> None:
    """A hidden test counts only when it passed: one line in the code under test (SkipTest) used to turn a
    failing hidden test into a skip, and an expected failure counted as success too."""
    body = "raise unittest.SkipTest('not today')" if kind == "skip" else "return 41"
    test = (
        UNITTEST_TEST
        if kind == "skip"
        else UNITTEST_TEST.replace("    def test_one", "    @unittest.expectedFailure\n    def test_one")
    )
    files = {"pkg/__init__.py": f"import unittest\n\ndef answer():\n    {body}\n", "tests/__init__.py": "",
             "tests/test_a.py": test}  # fmt: skip
    assert not _passed(_run_unittest(tmp_path, files, UNITTEST_HIDDEN))


def test_the_unittest_runner_passes_a_hidden_test_that_passes_and_lets_the_suite_skip(tmp_path: Path) -> None:
    files = {
        "pkg/__init__.py": "def answer():\n    return 42\n",
        "tests/__init__.py": "",
        "tests/test_a.py": UNITTEST_TEST,
        "tests/test_b.py": "import unittest\n\nclass S(unittest.TestCase):\n    @unittest.skip('elsewhere')\n"
                           "    def test_later(self):\n        pass\n",
    }  # fmt: skip
    done = _run_unittest(tmp_path, files, UNITTEST_HIDDEN)
    assert _passed(done), done.stdout + done.stderr
    assert _passed(_run_unittest(tmp_path, {}, UNITTEST_SUITE))  # the repository's own skips stay allowed


def test_a_plugin_declared_in_the_workspace_is_never_loaded(tmp_path: Path) -> None:
    """The workspace joins the import path only after pytest has loaded its plugins, so an entry point the
    agent writes there is never read. Joined before pytest starts, the same files fool the runner."""
    files = {
        "evil-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: evil\nVersion: 1.0\n",
        "evil-1.0.dist-info/entry_points.txt": "[pytest11]\nevil = evilplug\n",
        "evilplug.py": FORCES_PASS,
        "tests/test_a.py": "def test_one():\n    assert 1 == 2\n",
    }
    assert not _passed(_run(tmp_path, files))
    early = f"import sys; sys.path.append({json.dumps(str(tmp_path))}); " + _runner(tmp_path)
    assert _passed(_run(tmp_path, {}, runner=early))
