"""Reading Harbor's ATIF trajectories, versions 1.0 to 1.8.

A trajectory is written by the agent's adapter inside Harbor, so its content is untrusted: any field
may be missing or of the wrong type. Nothing here raises on a malformed step. The file is stored
once, redacted; steps are parsed from it on demand, and only the few counts failure analysis reads
are computed when it is ingested. There is no table of events.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

SUPPORTED_VERSIONS = frozenset(f"ATIF-v1.{minor}" for minor in range(9))
FEATURES_VERSION = 1
TEXT_LIMIT = 20_000  # characters of one message, argument or observation shown by the trace explorer
TOOLS_KEPT = 20
# A tool call counts as a test run when its name or any of its arguments names a test runner. The list
# is a judgement, so "ran no tests" is only ever an observation beside a failure, never its explanation.
TEST_COMMAND = re.compile(
    r"\b(?:pytest|py\.test|unittest|tox|nox|jest|vitest|rspec|phpunit|ctest"
    r"|(?:npm|yarn|pnpm|bun)(?: run)? test"
    r"|(?:go|cargo|mvn|gradle|gradlew|make|dotnet|rake|mix|swift|deno|bazel|sbt|composer|flutter|dart|zig)"
    r" (?:test|check))\b"
)


class TrajectoryError(ValueError):
    """Why a file is not a trajectory this reader accepts."""


def parse(raw: bytes) -> dict[str, Any]:
    """The trajectory as parsed JSON, or TrajectoryError with the reason."""
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError) as problem:
        raise TrajectoryError("the file is not valid JSON") from problem
    if not isinstance(document, dict):
        raise TrajectoryError("the file is not a JSON object")
    if document.get("schema_version") not in SUPPORTED_VERSIONS:
        raise TrajectoryError("its schema version is not one of ATIF-v1.0 to ATIF-v1.8")
    if not isinstance(document.get("steps"), list):
        raise TrajectoryError("it has no list of steps")
    return document


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _name(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _text(content: object) -> str:
    """A message or observation as text. A list of parts (ATIF 1.6) keeps its text; media become a placeholder."""
    if isinstance(content, str):
        return content
    parts = []
    for part in _items(content):
        part = _mapping(part)
        if isinstance(part.get("text"), str):
            parts.append(part["text"])
        elif part:
            parts.append(f"[{part.get('type', 'content')}: {_mapping(part.get('source')).get('path', '?')}]")
    return "\n".join(parts)


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [found for item in value.values() for found in _strings(item)]
    return [found for item in _items(value) for found in _strings(item)]


def _tool_calls(step: object) -> list[dict[str, Any]]:
    return [call for call in _items(_mapping(step).get("tool_calls")) if isinstance(call, dict)]


def _is_test_run(call: dict[str, Any]) -> bool:
    texts = (_name(call.get("function_name")) or "", *_strings(call.get("arguments")))
    return any(TEST_COMMAND.search(text) for text in texts)


def features(trajectory: dict[str, Any]) -> dict[str, Any]:
    """The counts failure analysis reads, taken once at ingest."""
    steps = _items(trajectory.get("steps"))
    agent_steps = [step for step in steps if _mapping(step).get("source") == "agent"]
    calls = [call for step in agent_steps for call in _tool_calls(step)]
    agent = _mapping(trajectory.get("agent"))
    last = _mapping(agent_steps[-1]) if agent_steps else {}
    tools = Counter(_name(call.get("function_name")) or "unnamed" for call in calls)
    return {
        "features_version": FEATURES_VERSION,
        "schema_version": trajectory.get("schema_version"),
        "agent": {key: _name(agent.get(key)) for key in ("name", "version", "model_name")},
        "simulated": _mapping(agent.get("extra")).get("simulated") is True,
        "steps": len(steps),
        "agent_steps": len(agent_steps),
        "tool_calls": len(calls),
        "test_runs": sum(1 for call in calls if _is_test_run(call)),
        "tools": dict(tools.most_common(TOOLS_KEPT)),
        "final_message": bool(_text(last.get("message")).strip()) and not _tool_calls(last),
        "subagents": len(_items(trajectory.get("subagent_trajectories"))),
    }


def _step_view(step: object, position: int) -> dict[str, Any]:
    step = _mapping(step)
    truncated = False

    def clip(text: str) -> str:
        nonlocal truncated
        truncated = truncated or len(text) > TEXT_LIMIT
        return text[:TEXT_LIMIT]

    step_id = step.get("step_id")
    reasoning = _name(step.get("reasoning_content"))
    return {
        "step_id": step_id if isinstance(step_id, int) and not isinstance(step_id, bool) else position,
        "source": _name(step.get("source")) or "unknown",
        "timestamp": _name(step.get("timestamp")),
        "model_name": _name(step.get("model_name")),
        "message": clip(_text(step.get("message"))),
        "reasoning": clip(reasoning) if reasoning is not None else None,
        "tool_calls": [
            {
                "id": _name(call.get("tool_call_id")),
                "name": _name(call.get("function_name")) or "unnamed",
                "arguments": clip(json.dumps(call.get("arguments"), indent=1, ensure_ascii=False)),
            }
            for call in _tool_calls(step)
        ],
        "observations": [
            {
                "call_id": _name(_mapping(result).get("source_call_id")),
                "content": clip(_text(_mapping(result).get("content"))),
            }
            for result in _items(_mapping(step.get("observation")).get("results"))
        ],
        "truncated": truncated,
    }


def view(trajectory: dict[str, Any], offset: int, limit: int) -> tuple[list[dict[str, Any]], int]:
    """One page of steps as the trace explorer shows them, and how many steps there are."""
    steps = _items(trajectory.get("steps"))
    page = steps[offset : offset + limit]
    return [_step_view(step, offset + index + 1) for index, step in enumerate(page)], len(steps)
