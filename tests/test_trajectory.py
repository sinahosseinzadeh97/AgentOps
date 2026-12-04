"""Reading ATIF trajectories: which files are accepted, what is counted at ingest, and how a step is shown."""

import json
from typing import Any

import pytest

from agenteval.trajectory import TEXT_LIMIT, TrajectoryError, features, parse, view


def _call(call_id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"tool_call_id": call_id, "function_name": name, "arguments": arguments}


def _trajectory(version: str = "ATIF-v1.8", **changes: Any) -> dict[str, Any]:
    steps = [
        {"step_id": 1, "source": "user", "message": "Fix the rounding."},
        {
            "step_id": 2,
            "source": "agent",
            "message": "",
            "reasoning_content": "The quantize call rounds to even.",
            "tool_calls": [_call("c1", "shell", command="git apply /tmp/fix.patch")],
            "observation": {"results": [{"source_call_id": "c1", "content": "exit 0\n"}]},
        },
        {
            "step_id": 3,
            "source": "agent",
            "message": "",
            "tool_calls": [
                _call("c2", "shell", command="cd /app && python3 -m unittest discover -s tests"),
                _call("c3", "Bash", command="pytest -q tests/test_money.py"),
            ],
            "observation": {"results": [{"source_call_id": "c2", "content": "OK"}, {"content": "2 passed"}]},
        },
        {"step_id": 4, "source": "agent", "message": "Done: half cents now round away from zero."},
    ]
    document = {"schema_version": version, "agent": {"name": "fixture", "version": "1"}, "steps": steps}
    return {**document, **changes}


def _raw(document: Any) -> bytes:
    return json.dumps(document).encode()


@pytest.mark.parametrize("minor", range(9))
def test_every_atif_version_from_1_0_to_1_8_is_read(minor: int) -> None:
    version = f"ATIF-v1.{minor}"
    assert parse(_raw(_trajectory(version)))["schema_version"] == version


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"{not json", "not valid JSON"),
        (b"[" * 100_000, "not valid JSON"),  # nesting deep enough to exhaust the parser
        (b"[1, 2]", "not a JSON object"),
        (_raw(_trajectory("ATIF-v2.0")), "ATIF-v1.0 to ATIF-v1.8"),
        (_raw({"agent": {}, "steps": []}), "ATIF-v1.0 to ATIF-v1.8"),
        (_raw({"schema_version": "ATIF-v1.8", "steps": "none"}), "no list of steps"),
    ],
)
def test_a_file_that_is_not_a_supported_trajectory_is_refused_with_the_reason(
    raw: bytes, reason: str
) -> None:
    with pytest.raises(TrajectoryError, match=reason):
        parse(raw)


def test_ingest_counts_what_failure_analysis_reads() -> None:
    found = features(_trajectory())
    assert found == {
        "features_version": 1,
        "schema_version": "ATIF-v1.8",
        "agent": {"name": "fixture", "version": "1", "model_name": None},
        "simulated": False,
        "steps": 4,
        "agent_steps": 3,
        "tool_calls": 3,
        "test_runs": 2,  # unittest and pytest; `git apply` is not a test run
        "tools": {"shell": 2, "Bash": 1},
        "final_message": True,
        "subagents": 0,
    }


def test_a_fixture_agent_is_recognised_as_simulated_from_its_own_trajectory() -> None:
    agent = {"name": "fixture", "version": "1", "extra": {"simulated": True, "variant": "alt-fix"}}
    assert features(_trajectory(agent=agent))["simulated"] is True
    assert features(_trajectory(agent={**agent, "extra": {"simulated": "yes"}}))["simulated"] is False


def test_an_agent_that_only_patched_ran_no_tests_and_one_that_stopped_mid_work_left_no_message() -> None:
    document = _trajectory()
    document["steps"] = document["steps"][:2]
    found = features(document)
    assert (found["test_runs"], found["tool_calls"], found["final_message"]) == (0, 1, False)


def test_a_step_is_shown_as_text_whatever_form_its_content_took() -> None:
    document = _trajectory()
    document["steps"][0]["message"] = [  # multimodal content, ATIF 1.6 and later
        {"type": "text", "text": "See the screenshot."},
        {"type": "image", "source": {"media_type": "image/png", "path": "shot.png"}},
    ]
    steps, total = view(document, offset=0, limit=3)
    assert total == 4 and [step["step_id"] for step in steps] == [1, 2, 3]
    assert steps[0]["message"] == "See the screenshot.\n[image: shot.png]"
    assert steps[1] == {
        "step_id": 2,
        "source": "agent",
        "timestamp": None,
        "model_name": None,
        "message": "",
        "reasoning": "The quantize call rounds to even.",
        "tool_calls": [
            {"id": "c1", "name": "shell", "arguments": '{\n "command": "git apply /tmp/fix.patch"\n}'}
        ],
        "observations": [{"call_id": "c1", "content": "exit 0\n"}],
        "truncated": False,
    }
    assert steps[2]["observations"][1] == {"call_id": None, "content": "2 passed"}
    assert view(document, offset=3, limit=50)[0][0]["message"].startswith("Done:")


def test_a_very_long_output_is_cut_and_marked() -> None:
    document = _trajectory()
    document["steps"][1]["observation"]["results"][0]["content"] = "x" * (TEXT_LIMIT + 500)
    step = view(document, offset=1, limit=1)[0][0]
    assert len(step["observations"][0]["content"]) == TEXT_LIMIT
    assert step["truncated"] is True


def test_malformed_steps_never_crash_the_reader() -> None:
    hostile = _trajectory(
        steps=[
            "not a step",
            {"step_id": "one", "source": 7, "message": None, "tool_calls": "many", "observation": []},
            {
                "source": "agent",
                "message": 12,
                "tool_calls": [3, {"function_name": None, "arguments": "rm -rf"}],
            },
            {
                "source": "agent",
                "tool_calls": [{"function_name": "sh", "arguments": {"cmd": ["pytest", {"k": 1}]}}],
            },
        ],
        agent="nobody",
        subagent_trajectories="none",
    )
    found = features(hostile)
    assert (found["steps"], found["agent_steps"], found["tool_calls"], found["test_runs"]) == (4, 2, 2, 1)
    assert found["agent"] == {"name": None, "version": None, "model_name": None}
    steps, total = view(hostile, offset=0, limit=10)
    assert total == 4 and len(steps) == 4
    assert (
        steps[0]["source"] == "unknown" and steps[0]["step_id"] == 1
    )  # numbered by position when it has no id


@pytest.mark.parametrize(
    "command",
    [
        "./gradlew test",
        "dotnet test",
        "bun test",
        "bundle exec rake test",
        "mix test",
        "swift test",
        "deno test",
    ],
)
def test_test_runners_of_other_ecosystems_count_as_test_runs(command: str) -> None:
    document = _trajectory()
    document["steps"][1]["tool_calls"] = [_call("c1", "shell", command=command)]
    document["steps"] = document["steps"][:2]
    assert features(document)["test_runs"] == 1
