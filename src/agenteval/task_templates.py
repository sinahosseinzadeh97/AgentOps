"""The fixed text of a generated task: Dockerfile, verifier entry point, test commands, toolchains.

Kept apart from the builder so the files an agent's container is made from can be read
in one place. `{name}` fields are filled by the builder from the spec and its toolchain;
nothing else varies.
"""

from __future__ import annotations

from dataclasses import dataclass

WORKSPACE = "/app"
AGENT_USER = "coder"
TESTS_DIR = "tests"

DOCKERFILE = """\
FROM {image}

# git, curl and bash are what coding agents install and work with; python3 runs the verifier.
RUN apt-get update \\
    && apt-get install -y --no-install-recommends git curl ca-certificates \\
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --shell /bin/bash coder

# The workspace holds the start commit and its ancestors only.
COPY repo.bundle /tmp/repo.bundle
RUN git clone -b main /tmp/repo.bundle /app \\
    && git -C /app remote remove origin \\
    && rm /tmp/repo.bundle \\
    && git config --system --add safe.directory /app \\
    && chown -R coder:coder /app
WORKDIR /app

# Leak guard: the build fails unless HEAD is the start commit, and fails if the real fix
# or a hidden test file is anywhere in the workspace's git objects.
RUN test "$(git -C /app rev-parse HEAD)" = {start} \\
    && ! git -C /app cat-file -e {fix}{hidden_guards}
{install}"""
HIDDEN_GUARD = " \\\n    && ! git -C /app cat-file -e {blob}"

SOLVE_SH = """\
#!/bin/bash
set -euo pipefail

solution_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
git -C /app apply "$solution_dir/reference.patch"
"""

VERIFY_PY = """\
import os
import subprocess
from pathlib import Path

from coding_checks import Task

# The hidden tests and the suite run the workspace's code as the agent's user
# (`coder`). Make sure that user cannot write where the verifier keeps its
# files and results before any of that code runs.
verifier_logs = Path("/logs/verifier")
if verifier_logs.is_symlink():
    raise RuntimeError("expected /logs/verifier to be a directory")
verifier_logs.mkdir(parents=True, exist_ok=True)
os.chown(verifier_logs, 0, 0)
verifier_logs.chmod(0o700)
for path in ("/tests", verifier_logs):
    writable = subprocess.run(
        ["/usr/sbin/runuser", "-u", "coder", "--", "/usr/bin/test", "-w", str(path)],
        check=False,
    )
    if writable.returncode != 1:
        raise RuntimeError(f"could not verify write protection for {path}")

task = Task()
task.protected_untouched("tests-untouched")
task.in_scope("in-scope")
task.hidden_tests("fixes-the-bug")
task.suite("no-regressions")
task.write()
"""

# ADR 0003. Each runner prints the token only after its framework finished, every test passed and at
# least one ran; the shell then requires exit status 0 AND that line as the last line of output. The
# code under test runs as the agent's user with a cleared environment and the workspace last on the path.
TEST_COMMAND = (
    'cd /app && out="$(/usr/sbin/runuser -u coder -- /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin '
    'HOME=/tmp LANG=C.UTF-8 {program} {token} {args})"; status=$?; printf \'%s\\n\' "$out"; '
    '[ "$status" -eq 0 ] && [ "$(printf \'%s\\n\' "$out" | tail -n 1)" = "RAN-TO-COMPLETION {token}" ]'
)
# After the token comes the rule, as for pytest below: `every-test-passes` for the hidden tests (a skip
# raised by the code under test, or an expected failure, is not a pass) or `no-test-fails` for the suite.
_UNITTEST_RUNNER = (
    "import sys, unittest; token = sys.argv.pop(1); "
    "every = {\"every-test-passes\": True, \"no-test-fails\": False}[sys.argv.pop(1)]; sys.path.append(\"/app\"); "
    "result = unittest.main(module=None, exit=False).result; "
    "ok = result.wasSuccessful() and result.testsRun > 0 and not (every and (result.skipped or result.expectedFailures)); "
    "print(\"RAN-TO-COMPLETION \" + token) if ok else None; sys.exit(0 if ok else 1)"
)  # fmt: skip
# pytest's exit status is not enough: code under test that calls pytest.exit(returncode=0) while a test
# runs ends the run with status 0 and tests never run. So the runner counts, through its own plugin, the
# tests collected, the tests whose teardown finished, the failed reports and the passed calls. After the
# token comes the rule: `every-test-passes` (hidden tests: a test the code under test skips or xfails
# does not count) or `no-test-fails` (the repository's suite, which may skip tests for its own reasons).
# The workspace joins the import path in pytest_load_initial_conftests: after pytest has loaded its
# plugins, so no entry point the agent writes in the workspace is ever read, and before the conftest files
# are imported, which may import the package under test. The plugin is a module made in memory, not a
# file, so nothing is written in the container; a module, because pytest 8 keeps plugins in a set.
_PYTEST_RUNNER = (
    "import sys, types, pytest; token = sys.argv.pop(1); "
    "every = {\"every-test-passes\": True, \"no-test-fails\": False}[sys.argv.pop(1)]; "
    "seen = dict(items=-1, done=0, failed=0, passed=0); "
    "watch = types.ModuleType(\"aes_watch\"); vars(watch).update("
    "pytest_load_initial_conftests=lambda early_config: sys.path.append(\"/app\"), "
    "pytest_collection_finish=lambda session: seen.update(items=len(session.items)), "
    "pytest_runtest_logreport=lambda report: seen.update("
    "done=seen[\"done\"] + (report.when == \"teardown\"), failed=seen[\"failed\"] + report.failed, "
    "passed=seen[\"passed\"] + (report.when == \"call\" and report.passed))); "
    "code = pytest.main(sys.argv[1:], plugins=[watch]); "
    "ok = code == 0 and seen[\"failed\"] == 0 and seen[\"items\"] > 0 and seen[\"done\"] == seen[\"items\"] "
    "and (seen[\"passed\"] == seen[\"items\"] or not every); "
    "print(\"RAN-TO-COMPLETION \" + token) if ok else None; sys.exit(0 if ok else 1)"
)  # fmt: skip


@dataclass(frozen=True)
class Toolchain:
    """How a task's repository is installed and tested inside its container (ADR 0019).

    The verifier itself is language-neutral and needs only python3 in the image; everything that
    depends on the repository's language and test framework is here.
    """

    name: str
    image: str  # the base image; it must have python3 at /usr/local/bin, which runs the verifier
    install: str  # Dockerfile text after the leak guard: the agent's phase has no network to install with
    requirements: str | None  # the start commit's file `install` reads; the builder checks it is pinned
    hidden_suffix: str  # a hidden test's file name: letters, digits, '_' and '-', then this
    first_command: str  # what the agent is expected to run first (controls.json, upstream's first-command)
    program: str  # the trusted runner a test command starts, before the token and the arguments
    suite_args: str
    hidden_args: str  # {pattern}: the one hidden test's name, or a glob for several; {files}: their paths
    suite_criterion: str
    restore: tuple[str, ...]  # files that decide how the tests run, always put back before they do
    cpus: int
    memory_mb: int


PYTHON_UNITTEST = Toolchain(
    name="python-unittest",
    image="python:3.12-slim-bookworm",
    install="",
    requirements=None,
    hidden_suffix=".py",
    first_command="python3 -m unittest discover -s tests -t .",
    program="/usr/local/bin/python3 -I -S -B -c '" + _UNITTEST_RUNNER + "'",
    suite_args="no-test-fails discover -s tests -t /app",
    hidden_args="every-test-passes discover -s tests -t /app -p {pattern}",
    suite_criterion="The repository's own unittest suite passes against the start commit's test files.",
    restore=(),
    cpus=1,
    memory_mb=1024,
)
PYTHON_PYTEST = Toolchain(
    name="python-pytest",
    image="python:3.12-slim-bookworm",
    install="""
# The start commit's requirements, pytest among them, are installed now: the agent's phase has no network.
# Wheels only and no dependency resolution, so no package's build script runs and the image holds exactly
# what the file pins; pip check fails the build if the file leaves out a dependency.
RUN python3 -m pip install --no-cache-dir --disable-pip-version-check --no-deps --only-binary :all: -r /app/requirements.txt \\
    && python3 -m pip check
""",
    requirements="requirements.txt",
    hidden_suffix=".py",
    first_command="python3 -m pytest",
    # No -S: pytest and the dependencies live in site-packages, which only root can write.
    program="/usr/local/bin/python3 -I -B -c '" + _PYTEST_RUNNER + "'",
    suite_args="no-test-fails -p no:cacheprovider --import-mode=append tests",
    hidden_args="every-test-passes -p no:cacheprovider --import-mode=append {files}",
    suite_criterion="The repository's own pytest suite passes against the start commit's test files.",
    # Every file pytest reads configuration or hooks from; pytest.toml and .pytest.toml since pytest 9.
    restore=(
        "**/conftest.py",
        "**/pytest.ini",
        "**/.pytest.ini",
        "**/pytest.toml",
        "**/.pytest.toml",
        "**/tox.ini",
        "**/setup.cfg",
        "**/pyproject.toml",
    ),
    cpus=1,
    memory_mb=1024,
)
TOOLCHAINS = {toolchain.name: toolchain for toolchain in (PYTHON_UNITTEST, PYTHON_PYTEST)}
DEFAULT_TOOLCHAIN = PYTHON_UNITTEST.name

TASK_TOML = """\
version = "1.0"

[metadata]
author_name = "AgentEval Studio"
tags = {tags}

[agent]
timeout_sec = 900
user = "coder"

[verifier]
timeout_sec = 300
user = "root"

[environment]
build_timeout_sec = 600
cpus = {cpus}
memory_mb = {memory_mb}
storage_mb = 2048

[metadata.relai]
id = {id}
behavior = {behavior}
split = {split}
agent_neutral = true

[metadata.relai.coding]
source = "history"
origin = {origin}
request = {request}
repo = {repo}
start_commit = {start}
fix_commit = {fix}
fix_date = {fix_date}
public = {public}
kind = {kind}
category = {category}
workspace = "/app"
primary = "fixes-the-bug"
synthetic = {synthetic}

[[metadata.relai.evaluators]]
id = "fixes-the-bug"
type = "code"
method = "exact"
criterion = {criterion}
min_score = 0.0
max_score = 1.0

[[metadata.relai.evaluators]]
id = "no-regressions"
type = "code"
method = "exact"
criterion = {suite_criterion}
min_score = 0.0
max_score = 1.0

[[metadata.relai.evaluators]]
id = "tests-untouched"
type = "code"
method = "exact"
criterion = "Existing test files are unchanged; new test files are allowed."
min_score = 0.0
max_score = 1.0

[[metadata.relai.evaluators]]
id = "in-scope"
type = "code"
method = "exact"
criterion = {scope_criterion}
min_score = 0.0
max_score = 1.0
"""
