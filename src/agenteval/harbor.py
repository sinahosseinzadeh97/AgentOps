"""Runs one trial through the pinned Harbor binary and reads back what it wrote.

Harbor is a subprocess, never an import: its trial directory is the contract. It gets a
scrubbed environment, an empty working directory and our hardening overlay on every run.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import signal
import subprocess
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from agenteval.config import Settings
from agenteval.redaction import CODEX_LOGIN_FILE

log = logging.getLogger("agenteval.harbor")

STOP_GRACE_SECONDS = 60
DOCKER_TIMEOUT_SECONDS = 60
LIFECYCLE_PLUGIN = "harbor_ext.live_plugin:LifecyclePlugin"
MAX_COST = Decimal(
    "999999.999999"
)  # what the cost column holds: more would fail the write of the whole result
MAX_COUNT = 2**63 - 1  # likewise for a token count
# A CLI's own login in place of an API key (ADR 0016), by the name of the variable that carries it.
# Codex signed in with ChatGPT talks to these hosts, and Harbor does not know to allow them.
LOGIN_HOSTS = {CODEX_LOGIN_FILE: ("chatgpt.com", "auth.openai.com")}
# Claude Code would use an API key before its subscription token unless told which one is meant.
LOGIN_FLAGS = {"CLAUDE_CODE_OAUTH_TOKEN": {"CLAUDE_FORCE_OAUTH": "1"}}
POLICY = "no-network"  # Harbor's name for: nothing but the hosts opened beside it
PHASES = ("setup", "agent", "verifier")
# What Harbor's own install of an agent downloads from, by the agent's Harbor name. They are open while
# the agent is set up and between its phases, never in its own phase or the verifier's. Each list was
# measured on a real install that called no model (spikes/agent_install.sh). An agent that is not listed
# is set up with no network at all, and a real one that is not listed cannot be registered or launched.
INSTALL_HOSTS = {
    # apt packages; nvm's installer, which clones nvm from github.com; Node; the Codex CLI itself.
    "codex": (
        "deb.debian.org",
        "raw.githubusercontent.com",
        "github.com",
        "nodejs.org",
        "registry.npmjs.org",
    ),
    "claude-code": ("deb.debian.org", "downloads.claude.ai"),  # apt packages; Anthropic's installer
}
# What a tool says its version is: it starts with a number. A word such as "latest" is a label, not a version.
_VERSION = re.compile(r"[0-9][0-9A-Za-z.+_-]{0,59}")


@dataclass(frozen=True)
class TrialSpec:
    task_dir: Path
    job_name: str
    agent: str
    model: str | None
    agent_kwargs: Mapping[str, Any]
    needs_network: bool
    credential_env: str | None = None  # the name of the one variable this agent's credential is in


@dataclass(frozen=True)
class TrialOutcome:
    """What a trial left behind. `rewards` is None when the verifier recorded nothing."""

    trial_dir: Path | None = None
    rewards: dict[str, float] | None = None
    exception_type: str | None = None
    n_input_tokens: int | None = None
    n_cache_tokens: int | None = None
    n_output_tokens: int | None = None
    cost_usd: Decimal | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # The agent's version as Harbor reported it: what the installed tool said, or for a pinned agent the pin.
    agent_version: str | None = None


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _count(value: object) -> int | None:
    return (
        value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT else None
    )


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _cost(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        cost = Decimal(str(value))
    except InvalidOperation:
        return None
    # A negative cost would make a budget grow, and one the column cannot hold would cost the trial its result.
    return cost if cost.is_finite() and 0 <= cost <= MAX_COST else None


def _version(value: object) -> str | None:
    """Harbor writes "unknown" for an agent that reports no version. That, and anything unlike one, is none."""
    if isinstance(value, str) and _VERSION.fullmatch(value):
        return value
    return None


def _rewards(value: object) -> dict[str, float] | None:
    """Numeric scores only. Anything else is dropped, and no usable score at all means no verdict."""
    if not isinstance(value, dict):
        return None
    scores = {
        str(key): float(score)
        for key, score in value.items()
        if isinstance(score, int | float) and not isinstance(score, bool) and math.isfinite(score)
    }
    return scores or None


def parse_result(path: Path) -> TrialOutcome:
    """Read a trial's result.json.

    Usage Harbor reports as null stays None: unavailable, not zero. A file that cannot be read or
    is not shaped as expected is a trial without a verdict, never a crash.
    """
    try:
        data = _mapping(json.loads(path.read_text()))
    except (OSError, ValueError) as problem:
        log.warning("unreadable result file %s: %s", path, problem)
        return TrialOutcome(trial_dir=path.parent)
    usage = _mapping(data.get("agent_result"))
    exception_type = _mapping(data.get("exception_info")).get("exception_type")
    return TrialOutcome(
        trial_dir=path.parent,
        rewards=_rewards(_mapping(data.get("verifier_result")).get("rewards")),
        exception_type=exception_type if isinstance(exception_type, str) else None,
        n_input_tokens=_count(usage.get("n_input_tokens")),
        n_cache_tokens=_count(usage.get("n_cache_tokens")),
        n_output_tokens=_count(usage.get("n_output_tokens")),
        cost_usd=_cost(usage.get("cost_usd")),
        started_at=_timestamp(data.get("started_at")),
        finished_at=_timestamp(data.get("finished_at")),
        agent_version=_version(_mapping(data.get("agent_info")).get("version")),
    )


def network_enforcement(spec: TrialSpec) -> str:
    return "harbor-policy" if spec.needs_network else "none-overlay"


def network_phases(spec: TrialSpec) -> dict[str, dict[str, Any]]:
    """What each phase of this trial is launched under: the policy, and the hosts opened beside it.

    `none` is a container without a network interface, for its whole life. Under `no-network` nothing
    but the listed hosts is reachable. Setup's hosts stay open between the phases too: it is the policy
    the container starts with. `model_host` is true where Harbor was left to open the host of the
    agent's model itself: in the agent's phase, when this worker names no host for it. Which host that
    is, is Harbor's choice and is not recorded. The command below is built from this value, so the
    record on an attempt is what Harbor was asked for.
    """
    if not spec.needs_network:
        return {phase: {"policy": "none", "hosts": [], "model_host": False} for phase in PHASES}
    hosts = {
        "setup": list(INSTALL_HOSTS.get(spec.agent, ())),
        "agent": list(LOGIN_HOSTS.get(spec.credential_env or "", ())),
        "verifier": [],
    }
    left_to_harbor = spec.model is not None and not hosts["agent"]
    return {
        phase: {"policy": POLICY, "hosts": hosts[phase], "model_host": phase == "agent" and left_to_harbor}
        for phase in PHASES
    }


def docker(*args: str) -> str:
    """Best effort: a Docker command that hangs or is missing must never cost a recorded result."""
    try:
        done = subprocess.run(
            ["docker", *args], capture_output=True, text=True, check=False, timeout=DOCKER_TIMEOUT_SECONDS
        )
    except (OSError, subprocess.SubprocessError) as problem:
        log.warning("docker %s did not complete: %s", args[0], problem)
        return ""
    return done.stdout


class HarborRunner:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._overlays = settings.repo_root / "harbor_ext"
        self._cwd = settings.jobs_dir / ".cwd"

    def command(self, spec: TrialSpec) -> list[str]:
        """The argument vector for one trial. Never a shell string."""
        command = [
            str(self.settings.harbor_bin), "run", "-e", "docker", "-p", str(spec.task_dir), "-a", spec.agent,
            "-o", str(self.settings.jobs_dir), "--job-name", spec.job_name, "-k", "1", "-n", "1",
            "--yes", "--quiet", "--no-delete",
            "--extra-docker-compose", str(self._overlays / "hardening.compose.yaml"),
        ]  # fmt: skip
        if not spec.needs_network:
            command += ["--extra-docker-compose", str(self._overlays / "no-network.compose.yaml")]
        else:  # the task's copy closes every phase (worker.under_policy); these open named hosts in one
            phases = network_phases(spec)
            for flag, phase in (("--allow-environment-host", "setup"), ("--allow-agent-host", "agent")):
                for host in phases[phase]["hosts"]:
                    command += [flag, host]
        command += ["--plugin", LIFECYCLE_PLUGIN, "--pk", f"path={self.events_path(spec.job_name)}"]
        if spec.model:
            command += ["-m", spec.model]
        for key, value in sorted(spec.agent_kwargs.items()):
            command += ["--ak", f"{key}={value if isinstance(value, str) else json.dumps(value)}"]
        return command

    def events_path(self, job_name: str) -> Path:
        """Where the lifecycle plugin writes this job's phases, one JSON line each."""
        return self.settings.jobs_dir / f"{job_name}.events.ndjson"

    def environment(self, spec: TrialSpec | None = None) -> dict[str, str]:
        """Only what Harbor needs. No provider credential reaches a trial by accident.

        The one exception is deliberate: the variable an agent's configuration names, passed on by name.
        Its value is read here, handed to the subprocess, and written nowhere.
        """
        environment = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", "/"),
            "HARBOR_TELEMETRY": "0",
            "PYTHONPATH": str(self.settings.repo_root),
        }
        name = spec.credential_env if spec else None
        if name and os.environ.get(name):
            environment[name] = os.environ[name]
            environment.update(LOGIN_FLAGS.get(name, {}))
        return environment

    def launch(self, spec: TrialSpec) -> subprocess.Popen[bytes]:
        self._cwd.mkdir(parents=True, exist_ok=True)
        with (self.settings.jobs_dir / f"{spec.job_name}.log").open("wb") as output:
            return subprocess.Popen(
                self.command(spec), cwd=self._cwd, env=self.environment(spec), stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip

    @staticmethod
    def pids_for(job_name: str) -> list[int]:
        """Harbor processes of this job, found by command line.

        A recorded pid can be missing (the worker died before writing it) or reused by another
        process, so the job name on the command line is the only identity that is trusted.
        """
        pattern = f"--job-name {re.escape(job_name)}"
        try:
            found = subprocess.run(
                ["pgrep", "-f", "--", pattern], capture_output=True, text=True, check=False, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            return []
        return [int(pid) for pid in found.stdout.split() if pid.isdigit() and int(pid) != os.getpid()]

    def _signal(self, job_name: str, signum: int) -> None:
        for pid in self.pids_for(job_name):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signum)

    def stop(self, job_name: str) -> None:
        """Ask Harbor to stop (it tears its containers down on SIGTERM), then make sure it is gone."""
        self._signal(job_name, signal.SIGTERM)
        deadline = time.monotonic() + STOP_GRACE_SECONDS
        while self.pids_for(job_name) and time.monotonic() < deadline:
            time.sleep(0.5)
        self._signal(job_name, signal.SIGKILL)

    def collect(self, job_name: str) -> TrialOutcome:
        results = sorted((self.settings.jobs_dir / job_name).glob("*/result.json"))
        return parse_result(results[0]) if results else TrialOutcome()

    def remove_leftovers(self, job_name: str) -> None:
        """Remove this job's containers, networks and image tag. Scoped by name: the daemon is shared."""
        job_dir = self.settings.jobs_dir / job_name
        for trial in (p for p in job_dir.iterdir() if p.is_dir()) if job_dir.is_dir() else ():
            project = trial.name.lower()
            label = f"label=com.docker.compose.project={project}"
            for kind, remove in (("ps -aq", "rm -f"), ("network ls -q", "network rm")):
                found = docker(*kind.split(), "--filter", label).split()
                if found:
                    docker(*remove.split(), *found)
            docker("rmi", f"{project}__env-main:latest")
