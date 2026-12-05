"""What a judge is given: the rubric, the task's own instruction and the attempt's stored evidence.

Evidence comes only from the redacted artifact store, through `evidence.read_artifact`, which refuses a
stored file that changed. The raw trial folder is never opened here. The instruction comes from the
content-addressed task store: it is the task author's text, not the agent's.

The request is one JSON document. Everything under `evidence` was written by the agent under test or
printed by its commands, so it can address whoever reads it. It is passed as JSON values and nothing
else: no text of it can end the data and start an instruction, because a JSON string has no way out of
itself. What a persuaded judge then answers is a different matter, and not one this module can settle.

Every text is bounded. An input that does not fit makes the request impossible to build, and the
assessment unavailable: a judge is never asked to rule on a part of the evidence, because the part it
did not see is where a change would hide what it wants unseen. Only a command's printed output is cut.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agenteval import evidence, rubrics
from agenteval.config import Settings
from agenteval.models import Artifact, Attempt, Rubric
from agenteval.trajectory import TEXT_LIMIT, TrajectoryError, parse, view

MAX_REQUEST_BYTES = 400_000  # the whole request
MAX_INSTRUCTION_BYTES = 32_000
# The largest stored artifact that is read whole. A trajectory is bounded by ingest, then by the request.
MAX_STORED_BYTES = {rubrics.DIFF: 200_000, rubrics.FACTS: 200_000}
OBSERVATION_LIMIT = 2_000  # characters of one command's output a judge is shown
CUT = "\n[cut: this output continues]"
# Of the verifier's facts a judge sees what changed, never what the hidden tests are or said.
FACT_KEYS = ("files_changed", "protected_changed", "out_of_scope")
ARTIFACT_OF = {
    rubrics.DIFF: evidence.DIFF,
    rubrics.TRAJECTORY: evidence.TRAJECTORY,
    rubrics.FACTS: evidence.FACTS,
}
REPOSITORY_CONTENT, EVIDENCE = "repository-content", "evidence"
DATA_CLASS = {
    rubrics.INSTRUCTION: REPOSITORY_CONTENT,
    rubrics.DIFF: REPOSITORY_CONTENT,
    rubrics.TRAJECTORY: EVIDENCE,
    rubrics.FACTS: EVIDENCE,
}
NO_EVIDENCE, TOO_LARGE = "no_evidence", "input_too_large"


class Unjudgeable(Exception):
    """Why no request can be built for this attempt and check. `code` is `no_evidence` or `input_too_large`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class JudgeRequest:
    """One request, as every judge reads it. `body` is its canonical form: what is hashed and measured."""

    check_id: str
    document: dict[str, Any]
    body: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()


def data_classes(content: dict[str, Any]) -> frozenset[str]:
    """The classes of data a request under this rubric carries: what a provider would have to be allowed."""
    return frozenset(DATA_CLASS[name] for name in content["inputs"])


def _stored(attempt: Attempt, name: str, settings: Settings) -> bytes:
    kind = ARTIFACT_OF[name]
    artifact: Artifact | None = next((a for a in attempt.artifacts if a.kind == kind), None)
    if artifact is None:
        raise Unjudgeable(NO_EVIDENCE, "no evidence was collected for this attempt")
    limit = MAX_STORED_BYTES.get(name)
    if limit is not None and (artifact.size_bytes or 0) > limit:
        raise Unjudgeable(TOO_LARGE, f"the stored {kind} is larger than the {limit} bytes a judge reads")
    try:
        return evidence.read_artifact(artifact, settings)
    except evidence.EvidenceError as problem:
        raise Unjudgeable(NO_EVIDENCE, str(problem)) from problem


def _instruction(attempt: Attempt) -> str:
    path = Path(attempt.task_version.path) / "instruction.md"
    try:
        if path.stat().st_size > MAX_INSTRUCTION_BYTES:
            raise Unjudgeable(
                TOO_LARGE, f"the task's instruction is larger than {MAX_INSTRUCTION_BYTES} bytes"
            )
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as problem:
        raise Unjudgeable(NO_EVIDENCE, "the task's instruction file cannot be read") from problem


def _steps(raw: bytes) -> list[dict[str, Any]]:
    """The trajectory as a judge reads it: what was said and run in full, what commands printed cut short.

    The agent's and the model's names are left out. The steps can still give either away, which is why a
    rubric that reads a trajectory is labelled unblinded.
    """
    try:
        document = parse(raw)
    except TrajectoryError as problem:
        raise Unjudgeable(NO_EVIDENCE, f"the stored trajectory cannot be read: {problem}") from problem
    steps, _ = view(document, 0, len(document["steps"]))
    shown = []
    for step in steps:
        whole = [
            step["message"],
            step["reasoning"] or "",
            *(call["arguments"] for call in step["tool_calls"]),
        ]
        if any(len(text) >= TEXT_LIMIT for text in whole):
            raise Unjudgeable(TOO_LARGE, f"step {step['step_id']} is longer than a judge reads whole")
        shown.append(
            {
                "step": step["step_id"],
                "source": step["source"],
                "message": step["message"],
                "reasoning": step["reasoning"],
                "tool_calls": [{"name": c["name"], "arguments": c["arguments"]} for c in step["tool_calls"]],
                "observations": [
                    o["content"]
                    if len(o["content"]) <= OBSERVATION_LIMIT
                    else o["content"][:OBSERVATION_LIMIT] + CUT
                    for o in step["observations"]
                ],
            }
        )
    return shown


def _facts(raw: bytes) -> dict[str, list[str]]:
    try:
        document = json.loads(raw)
    except ValueError as problem:
        raise Unjudgeable(NO_EVIDENCE, "the stored verifier facts cannot be read") from problem
    document = document if isinstance(document, dict) else {}
    return {
        key: [str(item) for item in document[key]] for key in FACT_KEYS if isinstance(document.get(key), list)
    }


def build(attempt: Attempt, rubric: Rubric, settings: Settings) -> JudgeRequest:
    """The request for one check of one attempt, or Unjudgeable with the reason. Reads the stores only.

    Nothing about who made the attempt is added: not the agent, the run, the experiment or the attempt's id.
    """
    content = rubric.content
    document: dict[str, Any] = {
        "check": rubric.check_id,
        "rubric": {
            "version": rubric.version,
            "guidance": content["guidance"],
            "criteria": content["criteria"],
            "verdicts": list(rubrics.verdicts(content)),
        },
    }
    given: dict[str, Any] = {}
    for name in content["inputs"]:
        if name == rubrics.INSTRUCTION:
            document["task"] = {"instruction": _instruction(attempt)}
        elif name == rubrics.DIFF:
            given["diff"] = _stored(attempt, name, settings).decode("utf-8", errors="replace")
        elif name == rubrics.TRAJECTORY:
            given["trajectory"] = _steps(_stored(attempt, name, settings))
        else:
            given["verifier_facts"] = _facts(_stored(attempt, name, settings))
    document["evidence"] = given
    body = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > MAX_REQUEST_BYTES:
        raise Unjudgeable(TOO_LARGE, f"the request would be {len(body)} bytes, more than {MAX_REQUEST_BYTES}")
    return JudgeRequest(rubric.check_id, document, body)
