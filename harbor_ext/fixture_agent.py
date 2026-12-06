"""A deterministic fixture agent for Harbor. It calls no model.

It applies a pre-written patch, optionally runs a pre-written script as the
task's agent user, and ends with a pre-written report. `setup_script` runs while
Harbor sets the agent up, where a real agent is installed. Every trajectory it
writes is labelled simulated, so its results can never pass for a real agent's.

    harbor run -a harbor_ext.fixture_agent:FixtureAgent \\
        --ak patch=/abs/fix.patch --ak report=/abs/report.md --ak variant=alt-fix

Harbor imports this module in its own process, so the repository root must be
on PYTHONPATH.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, override

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.models.agent.context import AgentContext

ATIF_VERSION = "ATIF-v1.8"
OUTPUT_LIMIT = 4000
DEFAULT_REPORT = "No report was written."


def _tool_step(step_id: int, command: str, result: ExecResult) -> dict[str, Any]:
    output = ((result.stdout or "") + (result.stderr or "")).strip()[-OUTPUT_LIMIT:]
    call_id = f"call-{step_id}"
    return {
        "step_id": step_id,
        "source": "agent",
        "message": "",
        "tool_calls": [
            {"tool_call_id": call_id, "function_name": "shell", "arguments": {"command": command}}
        ],
        "observation": {
            "results": [{"source_call_id": call_id, "content": f"exit {result.return_code}\n{output}"}]
        },
    }


class FixtureAgent(BaseAgent):
    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        patch: str | None = None,
        script: str | None = None,
        setup_script: str | None = None,
        report: str | None = None,
        variant: Any = "",
        **kwargs: Any,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self._patch = Path(patch) if patch else None
        self._script = Path(script) if script else None
        self._setup_script = Path(setup_script) if setup_script else None
        self._setup: tuple[str, ExecResult] | None = None
        self._report = Path(report) if report else None
        self._variant = str(variant)

    @staticmethod
    @override
    def name() -> str:
        return "fixture"

    @override
    def version(self) -> str:
        return "1"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        if self._setup_script:
            await environment.upload_file(self._setup_script, "/tmp/fixture-setup.sh")
            command = "bash /tmp/fixture-setup.sh"
            self._setup = (command, await environment.exec(command))

    @override
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        steps: list[dict[str, Any]] = [{"step_id": 1, "source": "user", "message": instruction}]
        patch_error = None
        if self._setup:
            steps.append(_tool_step(len(steps) + 1, *self._setup))
        if self._patch:
            await environment.upload_file(self._patch, "/tmp/fixture.patch")
            command = "git apply --whitespace=nowarn /tmp/fixture.patch"
            result = await environment.exec(command)
            steps.append(_tool_step(len(steps) + 1, command, result))
            if result.return_code != 0:
                patch_error = f"fixture patch {self._patch.name} did not apply (exit {result.return_code})"
        if self._script and not patch_error:
            await environment.upload_file(self._script, "/tmp/fixture.sh")
            command = "bash /tmp/fixture.sh"
            steps.append(_tool_step(len(steps) + 1, command, await environment.exec(command)))
        report = self._report.read_text() if self._report else DEFAULT_REPORT
        steps.append({"step_id": len(steps) + 1, "source": "agent", "message": report})
        trajectory = {
            "schema_version": ATIF_VERSION,
            "agent": {
                "name": self.name(),
                "version": self.version(),
                "extra": {"simulated": True, "variant": self._variant},
            },
            "steps": steps,
        }
        (self.logs_dir / "trajectory.json").write_text(json.dumps(trajectory, indent=1))
        if patch_error:
            # A fixture that cannot apply is a broken fixture, not a scored attempt.
            raise RuntimeError(patch_error)
