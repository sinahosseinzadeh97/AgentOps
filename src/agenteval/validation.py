"""Runs the vendored upstream checkers on a task and reads back what they found.

`check_task.py` is static: it reads the task and inspects its git bundle. `controls.py`
builds the task's image and runs every known change through the real verifier in fresh
offline containers. Both run as subprocesses with a scrubbed environment and a working
folder made for that one run, so nothing they write lands in this repository.

Upstream's controls runner never removes its image and has only fixed inner timeouts, so
this adapter owns both: one overall timeout, and cleanup by this task's exact image tag.
Other projects run the same script against the same Docker daemon, so nothing is ever
removed by name prefix.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from agenteval.config import REPO_ROOT
from agenteval.harbor import docker
from agenteval.tasks import VALIDATION_KINDS, dir_digest, read_task, record_validation

UPSTREAM_BIN = REPO_ROOT / "third_party/relai/bin"
CHECK_TIMEOUT_SECONDS = 300
CONTROLS_TIMEOUT_SECONDS = 1800
OUTPUT_TAIL = 2000
KINDS = VALIDATION_KINDS


@dataclass(frozen=True)
class Validation:
    """One checker's verdict on a task at one content digest."""

    kind: str
    ok: bool
    digest: str
    report: dict[str, Any]


def _environment() -> dict[str, str]:
    """What git and the docker client need, and no credential that happens to be exported."""
    keep = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")
    return {name: os.environ[name] for name in keep if name in os.environ}


def _run(script: Path, task_dir: Path, relai_dir: str, extra: list[str], timeout: float) -> tuple[str, bool]:
    """Run one vendored script to the end or to the timeout. Returns (output, timed out)."""
    # Absolute: the script runs in its own working folder, where a relative task path means nothing.
    command = [sys.executable, "-I", str(script), str(task_dir.resolve()), "--relai-dir", relai_dir, *extra]
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=_environment(),
        cwd=relai_dir, start_new_session=True,
    )  # fmt: skip
    try:
        return process.communicate(timeout=timeout)[0], False
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)  # the script and the docker clients it started
        return process.communicate()[0], True
    except BaseException:
        # Ctrl-C does not reach the script (it has its own session). Stop it here, before the caller
        # cleans up, or it would go on building images after its image was removed.
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise


def _documents(output: str) -> list[dict[str, Any]]:
    """The JSON reports check_task.py prints one after another."""
    decoder, found, position = json.JSONDecoder(), [], 0
    while (start := output.find("{", position)) != -1:
        try:
            document, position = decoder.raw_decode(output, start)
        except ValueError:
            position = start + 1
            continue
        if isinstance(document, dict) and {"title", "ok", "errors"} <= document.keys():
            found.append(document)
    return found


def check_task(task_dir: Path, *, script: Path = UPSTREAM_BIN / "check_task.py") -> Validation:
    """Upstream's static checks: task format, leak guards, bundle contents, protected snapshot."""
    digest = dir_digest(task_dir)
    with tempfile.TemporaryDirectory(prefix="aes-relai-") as relai_dir:
        # --no-harbor: upstream would load the task through `uv tool run harbor`, a download.
        output, timed_out = _run(
            script, task_dir, relai_dir, ["--json", "--no-harbor"], CHECK_TIMEOUT_SECONDS
        )
    documents = _documents(output)
    if timed_out or not any(document["title"].startswith("task ") for document in documents):
        problem = "the checker timed out" if timed_out else "the checker printed no report for the task"
        return Validation("check", False, digest, {"problem": problem, "output_tail": output[-OUTPUT_TAIL:]})
    if dir_digest(task_dir) != digest:
        problem = "the task changed while it was checked, so this run says nothing about either version"
        return Validation("check", False, digest, {"problem": problem, "documents": documents})
    ok = all(document["ok"] is True and not document["errors"] for document in documents)
    # Harbor's own loading of the task is not part of this verdict; the fixture matrix covers it.
    return Validation("check", ok, digest, {"documents": documents, "harbor_loading": "skipped"})


def controls_image(task_dir: Path, digest: str) -> str:
    """The image tag upstream controls.py builds for this task at this digest."""
    return f"relai-controls-{task_dir.name}:{digest[:12]}"


def _remove_image(image: str) -> None:
    """This task's controls image and any container left running from it. Exact tag only."""
    containers = docker("ps", "-aq", "--filter", f"ancestor={image}").split()
    if containers:
        docker("rm", "-f", *containers)
    docker("rmi", image)


def _expected_controls(task_dir: Path) -> set[str]:
    """Controls a complete run must report: upstream's two built-in ones and every one the task declares."""
    try:
        declared = json.loads((task_dir / "controls" / "controls.json").read_text()).get("controls", [])
    except (OSError, ValueError, AttributeError):
        declared = []
    return {"start", "reference"} | {str(c.get("id")) for c in declared if isinstance(c, dict)}


def run_controls(
    task_dir: Path,
    *,
    script: Path = UPSTREAM_BIN / "controls.py",
    timeout: float = CONTROLS_TIMEOUT_SECONDS,
) -> Validation:
    """Every control of the task through the real verifier, in fresh offline containers."""
    digest = dir_digest(task_dir)
    with tempfile.TemporaryDirectory(prefix="aes-relai-") as relai_dir:
        try:
            output, timed_out = _run(script, task_dir, relai_dir, ["--engine", "docker"], timeout)
        finally:
            _remove_image(controls_image(task_dir, digest))
        record_path = Path(relai_dir) / "work" / "controls" / f"{task_dir.name}.json"
        try:
            record = json.loads(record_path.read_text())  # controls.py prints no JSON; this is its record
        except (OSError, ValueError):
            record = None
    problem = None
    if timed_out:
        problem = f"the controls timed out after {timeout:g} s"
    elif not isinstance(record, dict) or not isinstance(record.get("controls"), list):
        problem = "the controls left no record"
    elif record.get("partial"):
        problem = "the record is partial: not every control ran"
    elif record.get("digest") != digest or dir_digest(task_dir) != digest:
        problem = "the record is about different content: the task changed while its controls ran"
    elif missing := sorted(_expected_controls(task_dir) - {str(c.get("id")) for c in record["controls"]}):
        problem = f"the record says nothing about controls that did not run: {', '.join(missing)}"
    if problem:
        return Validation(
            "controls", False, digest, {"problem": problem, "output_tail": output[-OUTPUT_TAIL:]}
        )
    return Validation("controls", record.get("ok") is True, digest, record)


def validate_task(session: Session, task_dir: Path) -> list[Validation]:
    """Run the static check, then the controls if it passed, and record each verdict."""
    key, _evaluators, _primary = read_task(task_dir)
    results = [check_task(task_dir)]
    if results[0].ok:  # controls build an image from the task; do not build one that failed its leak checks
        results.append(run_controls(task_dir))
    for result in results:
        record_validation(session, key, result)
    return results


def failures(result: Validation) -> list[str]:
    """Why a validation did not pass, in one line each."""
    report = result.report
    found = [report["problem"]] if report.get("problem") else []
    found += [error for document in report.get("documents", []) for error in document.get("errors", [])]
    found += [f"{c.get('id')}: {c.get('detail')}" for c in report.get("controls", []) if not c.get("ok")]
    return found
