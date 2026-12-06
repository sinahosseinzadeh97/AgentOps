"""Agent configurations. A configuration is immutable and identified by a hash of how it runs.

`kind` keeps three things apart for good: `reference` (Harbor's oracle and nop),
`simulated` (the fixture agent, which calls no model) and `real` (a model-backed agent).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval.harbor import INSTALL_HOSTS
from agenteval.models import AgentConfig
from agenteval.redaction import named_like_a_credential

FIXTURE = "harbor_ext.fixture_agent:FixtureAgent"
INSTRUCTED = "harbor_ext.instructed_agent:InstructedAgent"
TASK_PREFIX = "task:"  # a kwarg value starting with this is a file inside the task being run
# A kwarg with exactly this value is where the agent takes its instruction file: the worker puts the path
# of the run's bundle there, and leaves the kwarg out for a run that has none.
BUNDLE_MARK = "bundle:"

# Each of these ran real trials on this machine: the M0 spikes (S2, S4) and the M2 fixture matrix.
# The three fixture agents apply a control every task carries: a different correct fix, a
# plausible wrong one, and the real fix plus a break an existing test must catch.
BUILT_IN: tuple[dict[str, Any], ...] = (
    {"name": "oracle", "kind": "reference", "harbor_agent": "oracle", "kwargs": {}},
    {"name": "nop", "kind": "reference", "harbor_agent": "nop", "kwargs": {}},
    {
        "name": "fixture-alt-fix",
        "kind": "simulated",
        "harbor_agent": FIXTURE,
        "kwargs": {"patch": TASK_PREFIX + "controls/alt-fix.patch", "variant": "alt-fix"},
    },
    {
        "name": "fixture-wrong-fix",
        "kind": "simulated",
        "harbor_agent": FIXTURE,
        "kwargs": {"patch": TASK_PREFIX + "controls/wrong-fix.patch", "variant": "wrong-fix"},
    },
    {
        "name": "fixture-regression",
        "kind": "simulated",
        "harbor_agent": FIXTURE,
        "kwargs": {"patch": TASK_PREFIX + "controls/regression.patch", "variant": "regression"},
    },
    # Applies whichever control its instruction file names for the task, so that changing the file
    # changes what it does. It proves the optimization loop; it says nothing about any real agent.
    {
        "name": "sim-instructed",
        "kind": "simulated",
        "harbor_agent": INSTRUCTED,
        "kwargs": {"controls": TASK_PREFIX + "controls/controls.json", "instructions": BUNDLE_MARK},
    },
)


def takes_instructions(agent: AgentConfig) -> bool:
    """Whether this agent reads an instruction file. One that does not is never given a bundle."""
    return BUNDLE_MARK in agent.kwargs.values()


def config_hash(harbor_agent: str, model: str | None, kwargs: dict[str, Any], needs_network: bool) -> str:
    canonical = json.dumps([harbor_agent, model, kwargs, needs_network], sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def add_agent(
    session: Session, *, name: str, kind: str, harbor_agent: str, kwargs: dict[str, Any],
    model: str | None = None, needs_network: bool = False, verification: str = "unverified",
    provider: str | None = None, credential_env: str | None = None, registered_by: str = "system",
) -> AgentConfig:  # fmt: skip
    """Record a configuration, or return the existing one with the same name."""
    existing = session.scalar(select(AgentConfig).where(AgentConfig.name == name))
    if existing:
        return existing
    agent = AgentConfig(
        name=name, kind=kind, harbor_agent=harbor_agent, model=model, kwargs=kwargs, needs_network=needs_network,
        config_hash=config_hash(harbor_agent, model, kwargs, needs_network), verification=verification,
        provider=provider, credential_env=credential_env, registered_by=registered_by,
    )  # fmt: skip
    session.add(agent)
    session.flush()
    return agent


_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,59}$")
# One of Harbor's own agents, by its name. Never `module:Class`: that is code Harbor would import on the host.
_HARBOR_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_PROVIDER = re.compile(r"^[a-z0-9][a-z0-9.-]{0,62}$")
_ENV = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
MAX_MODEL = 120
# Three numbers and an optional suffix, as npm and both vendors publish. Harbor writes the version into a
# shell command it runs in the container and reads a value like `1.10` as a number, so nothing looser is
# taken. The API's request model uses the same pattern.
_NUMBER = "(?:0|[1-9][0-9]{0,5})"
VERSION_PATTERN = rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-[0-9A-Za-z]{{1,20}}(?:\.[0-9A-Za-z]{{1,20}}){{0,3}})?"
_VERSION = re.compile(VERSION_PATTERN)


def _refuse(message: str, code: str = "agent_refused") -> Exception:
    from agenteval.experiments import ExperimentError  # that module reads this one

    return ExperimentError(code, message)


def register_agent(
    session: Session, *, name: str, harbor_agent: str, model: str, provider: str, credential_env: str,
    registered_by: str, version: str | None = None,
) -> AgentConfig:  # fmt: skip
    """Record a model-backed agent. It is unverified: nothing here has run it, and registering runs nothing.

    Its credential is named, never given: only the name of an environment variable is stored. `version`
    pins the release of the agent's tool that Harbor installs in every trial; without it each trial
    installs whatever is newest that day, and the configuration says so by having none.
    """
    registered_by = registered_by.strip()
    if not _NAME.match(name):
        raise _refuse("an agent's name is lowercase letters, digits, . _ and -, at most 60 characters")
    if not _HARBOR_NAME.match(harbor_agent) or harbor_agent in ("oracle", "nop"):
        raise _refuse("a registered agent names one of Harbor's own model-backed agents, such as codex")
    if harbor_agent not in INSTALL_HOSTS:
        # Setup is closed to every host that is not listed for the agent, so this one could never be installed.
        raise _refuse(
            f"nobody has measured what Harbor's install of {harbor_agent} downloads from: run "
            f"spikes/agent_install.sh {harbor_agent} and add its hosts to harbor.INSTALL_HOSTS"
        )
    if not 1 <= len(model) <= MAX_MODEL or model != model.strip():
        raise _refuse(f"a model is named in 1 to {MAX_MODEL} characters")
    if not _PROVIDER.match(provider):
        raise _refuse("a provider is named in lowercase letters, digits, . and -")
    if not _ENV.match(credential_env) or not named_like_a_credential(credential_env):
        raise _refuse(
            "a credential is given as the name of an environment variable, in capitals, that reads as a "
            "credential (KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL or AUTH): only then is its value kept "
            "out of stored evidence"
        )
    if not 1 <= len(registered_by) <= 80:
        raise _refuse("registered_by is a name of 1 to 80 characters")
    if version is not None and not _VERSION.fullmatch(version):
        raise _refuse("a version is three numbers, such as 0.174.0, with an optional -suffix; never `latest`")
    if session.scalar(select(AgentConfig.id).where(AgentConfig.name == name)):
        raise _refuse(
            f"an agent named {name} is already recorded: a configuration never changes", "agent_exists"
        )
    return add_agent(
        session, name=name, kind="real", harbor_agent=harbor_agent, model=model, needs_network=True,
        kwargs={"version": version} if version else {},
        provider=provider, credential_env=credential_env, registered_by=registered_by,
    )  # fmt: skip


def seed_agents(session: Session) -> list[AgentConfig]:
    return [add_agent(session, verification="verified", **spec) for spec in BUILT_IN]
