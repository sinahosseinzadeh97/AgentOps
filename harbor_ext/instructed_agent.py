"""A simulated agent whose behaviour on a task is decided by its instruction file. It calls no model.

    harbor run -a harbor_ext.instructed_agent:InstructedAgent \\
        --ak controls=/abs/task/controls/controls.json --ak instructions=/abs/instructions.md

It exists so that the optimization loop can be proven on real containers at no cost: change the file and
the agent does something else. The file names, per task, which of the task's own control patches to
apply (instructed_decide.py). This process runs on the host and never reads the file: it copies the
file into the container, with the program that reads it, and runs that program there.

It is deterministic, and every trajectory it writes is labelled simulated. Nothing it produces is
evidence about a real agent. Harbor imports this module in its own process, so the repository root must
be on PYTHONPATH.
"""

from __future__ import annotations

import json
import shlex
import tomllib
from pathlib import Path
from typing import Any, override

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from harbor_ext.fixture_agent import ATIF_VERSION, _tool_step

WORK = "/tmp/agenteval-sim"  # outside the workspace, so nothing here is part of the change that is graded
DECIDE = Path(__file__).with_name("instructed_decide.py")
REPORT = "Simulated agent: I did what my instruction file names for this task, and ran no tests."


class InstructedAgent(BaseAgent):
    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        controls: str,
        instructions: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self._patches = Path(controls).parent  # `controls` is the task's controls.json
        self._instructions = Path(instructions) if instructions else None
        with (self._patches.parent / "task.toml").open("rb") as task:
            self._task = str(tomllib.load(task)["metadata"]["relai"]["id"])

    @staticmethod
    @override
    def name() -> str:
        return "sim-instructed"

    @override
    def version(self) -> str:
        return "1"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        await environment.exec(f"mkdir -p {WORK}/patches")
        await environment.upload_dir(self._patches, f"{WORK}/patches")
        await environment.upload_file(DECIDE, f"{WORK}/decide.py")
        if self._instructions:
            await environment.upload_file(self._instructions, f"{WORK}/instructions.md")
        command = (
            f"python3 -I -S {WORK}/decide.py {shlex.quote(self._task)} {WORK}/instructions.md {WORK}/patches"
        )
        result = await environment.exec(command)
        trajectory = {
            "schema_version": ATIF_VERSION,
            "agent": {
                "name": self.name(),
                "version": self.version(),
                "extra": {"simulated": True, "variant": "instructed"},
            },
            "steps": [
                {"step_id": 1, "source": "user", "message": instruction},
                _tool_step(2, command, result),
                {"step_id": 3, "source": "agent", "message": REPORT},
            ],
        }
        (self.logs_dir / "trajectory.json").write_text(json.dumps(trajectory, indent=1))
        if result.return_code != 0:
            # A patch the instructions name but that does not apply is a broken fixture, not a scored attempt.
            raise RuntimeError(f"the simulated agent's change did not apply (exit {result.return_code})")
