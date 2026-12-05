"""Agent configurations. A configuration is immutable and identified by a hash of how it runs.

`kind` keeps three things apart for good: `reference` (Harbor's oracle and nop),
`simulated` (the fixture agent, which calls no model) and `real` (a model-backed agent).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenteval.models import AgentConfig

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
) -> AgentConfig:  # fmt: skip
    """Record a configuration, or return the existing one with the same name."""
    existing = session.scalar(select(AgentConfig).where(AgentConfig.name == name))
    if existing:
        return existing
    agent = AgentConfig(
        name=name, kind=kind, harbor_agent=harbor_agent, model=model, kwargs=kwargs, needs_network=needs_network,
        config_hash=config_hash(harbor_agent, model, kwargs, needs_network), verification=verification,
    )  # fmt: skip
    session.add(agent)
    session.flush()
    return agent


def seed_agents(session: Session) -> list[AgentConfig]:
    return [add_agent(session, verification="verified", **spec) for spec in BUILT_IN]
