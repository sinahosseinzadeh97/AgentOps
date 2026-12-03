"""The fixed text of a generated task: Dockerfile, verifier entry point, test commands.

Kept apart from the builder so the files an agent's container is made from can be read
in one place. `{name}` fields are filled by the builder; nothing else varies.
"""

from __future__ import annotations

WORKSPACE = "/app"
AGENT_USER = "coder"
TESTS_DIR = "tests"
FIRST_COMMAND = "python3 -m unittest discover -s tests -t ."

DOCKERFILE = """\
FROM python:3.12-slim-bookworm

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
"""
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

# ADR 0003. The runner prints the token only after unittest finished, every test passed and at
# least one ran; the shell then requires exit status 0 AND that line as the last line of output.
_RUNNER = (
    "import sys, unittest; token = sys.argv.pop(1); sys.path.append(\"/app\"); "
    "result = unittest.main(module=None, exit=False).result; "
    "ok = result.wasSuccessful() and result.testsRun > 0; "
    "print(\"RAN-TO-COMPLETION \" + token) if ok else None; sys.exit(0 if ok else 1)"
)  # fmt: skip
TEST_COMMAND = (
    'cd /app && out="$(/usr/sbin/runuser -u coder -- /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin '
    "HOME=/tmp LANG=C.UTF-8 /usr/local/bin/python3 -I -S -B -c '" + _RUNNER + "' "
    '{token} discover -s tests -t /app{pattern})"; status=$?; printf \'%s\\n\' "$out"; '
    '[ "$status" -eq 0 ] && [ "$(printf \'%s\\n\' "$out" | tail -n 1)" = "RAN-TO-COMPLETION {token}" ]'
)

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
cpus = 1
memory_mb = 1024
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
criterion = "The repository's own unittest suite passes against the start commit's test files."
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
