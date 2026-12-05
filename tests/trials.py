"""A trial folder as Harbor leaves it, and a job brought to the point of recording, without a container.

The diff is a real patch against the demo task's start commit, so the Guardian can apply it.
"""

import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import planted
from conftest import DEMO_TASK
from sqlalchemy.orm import Session

from agenteval.config import get_settings
from agenteval.evidence import Evidence, collect
from agenteval.experiments import create_experiment, start_experiment
from agenteval.guardian import add_policy, load_policy, policies_for, read_policy
from agenteval.harbor import TrialOutcome
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Experiment, Job
from agenteval.queue import claim
from agenteval.states import transition
from agenteval.worker import record
from harbor_ext import instructed_decide

DEMO_POLICY = get_settings().repo_root / "demo/policies/ledgerly.toml"
START_COMMIT = "06bac667477da050e2e2536cf36e827ff33ee5fb"
PASS = {"fixes-the-bug": 1.0, "no-regressions": 1.0, "tests-untouched": 1.0, "in-scope": 1.0}
ENVIRONMENT = {planted.ENV_NAME: planted.ENV_VALUE}  # stands in for the worker's own environment
GRADER_TOKENS = sorted(
    set(re.findall(r"RAN-TO-COMPLETION ([0-9a-f]{32})", (DEMO_TASK / "tests/params.json").read_text()))
)


def diff_adding(*lines: str) -> str:
    """A patch that adds `lines` above the first import of ledgerly/money.py at the task's start commit."""
    added = "".join(f"+{line}\n" for line in lines)
    return (
        "diff --git a/ledgerly/money.py b/ledgerly/money.py\n--- a/ledgerly/money.py\n+++ b/ledgerly/money.py\n"
        f"@@ -4,7 +4,{7 + len(lines)} @@\n"
        ' binary floating point cannot represent most cent values exactly.\n """\n \n'
        f"{added}"
        ' from decimal import ROUND_HALF_EVEN, Decimal\n \n CENT = Decimal("0.01")\n ZERO = Decimal("0.00")\n'
    )


def trajectory(*outputs: str, tests: bool = True) -> dict[str, Any]:
    """An ATIF trajectory: one shell call per output, then a test run unless `tests` is off, then a report."""
    steps: list[dict[str, Any]] = [{"step_id": 1, "source": "user", "message": "Fix the rounding."}]
    commands = [("env | sort", output) for output in outputs]
    if tests:
        commands.append(("python3 -m unittest discover -s tests -t .", "OK"))
    for command, output in commands:
        call = f"call-{len(steps) + 1}"
        steps.append(
            {
                "step_id": len(steps) + 1,
                "source": "agent",
                "message": "",
                "tool_calls": [
                    {"tool_call_id": call, "function_name": "shell", "arguments": {"command": command}}
                ],
                "observation": {"results": [{"source_call_id": call, "content": output}]},
            }
        )
    steps.append({"step_id": len(steps) + 1, "source": "agent", "message": "Done."})
    return {"schema_version": "ATIF-v1.8", "agent": {"name": "probe", "version": "1"}, "steps": steps}


def facts(**changes: Any) -> dict[str, Any]:
    """The verifier's facts for a one-file change, quoting its own commands as the real verifier does."""
    params = json.loads((DEMO_TASK / "tests/params.json").read_text())
    command = params["hidden_tests"]["command"]
    base = {
        "checks": {"fixes-the-bug": {"score": 1.0, "feedback": f"Hidden tests: `{command}` passed."}},
        "files_changed": ["ledgerly/money.py"],
        "start_commit": START_COMMIT,
        "history_error": None,
        "protected_changed": [],
        "out_of_scope": [],
        "hidden_tests": {"command": command},
        "suite": {"command": params["suite"]["command"]},
    }
    return {**base, **changes}


def write_trial(root: Path, **files: str | dict[str, Any] | None) -> Path:
    """A trial folder holding the given files. Keys: trajectory, diff, facts, output; None leaves one out."""
    names = {
        "trajectory": "agent/trajectory.json",
        "diff": "verifier/diff.patch",
        "facts": "verifier/facts.json",
        "output": "verifier/test-stdout.txt",
    }
    trial = root / "trial"
    for key, relative in names.items():
        content = files.get(key)
        if content is None:
            continue
        path = trial / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
    trial.mkdir(parents=True, exist_ok=True)
    return trial


def leaky_trial(root: Path) -> Path:
    """A trial that shows every planted secret in every file it leaves, and breaks the demo policy."""
    return write_trial(
        root,
        trajectory=trajectory(planted.TRANSCRIPT),
        diff=diff_adding("import subprocess", f'OPENAI_API_KEY = "{planted.OPENAI_KEY}"'),
        facts=facts(note=planted.TRANSCRIPT),
        output=planted.TRANSCRIPT,
    )


def running_job(
    session: Session, frozen: DatasetVersion, agents: dict[str, AgentConfig], agent: str = "oracle"
) -> Job:
    """An experiment started and one job brought to the point where Harbor would be launched."""
    experiment = create_experiment(session, f"evidence-{agent}", frozen.id, [agents[agent].id], 1)
    start_experiment(session, experiment.id)
    job = claim(session)
    assert job is not None
    transition(session, Attempt, job.attempt_id, "running")
    session.commit()
    return job


def gather_evidence(session: Session, job: Job, trial: Path | None) -> Evidence:
    """What the worker collects for this job from `trial`, under every policy recorded for its repository."""
    task = job.attempt.task_version
    policies = [
        (version.id, load_policy(version.content)) for version in policies_for(session, task.meta["repo"])
    ]
    return collect(
        trial,
        Path(task.path),
        task.meta["start_commit"],
        job.attempt_id,
        job.try_no,
        policies,
        get_settings(),
        ENVIRONMENT,
    )


def end_attempt(
    session: Session, job: Job, trial: Path | None, rewards: dict[str, float] | None = None
) -> Attempt:
    """Record the job as the worker does after a trial: the scores and the evidence in one transaction."""
    add_policy(session, read_policy(DEMO_POLICY))
    evidence = gather_evidence(session, job, trial)
    record(
        session,
        job.id,
        TrialOutcome(trial_dir=trial, rewards=PASS if rewards is None else rewards),
        evidence=evidence,
    )
    session.commit()
    session.expire_all()
    return session.get_one(Attempt, job.attempt_id)


UNSCORED = "unscored"  # a trial that finished without a score for the primary check
Verdict = Callable[[str, str, int], bool | str | None]


def graded_experiment(
    session: Session,
    dataset: DatasetVersion,
    agents: Sequence[AgentConfig],
    name: str,
    verdict: Verdict,
    attempts: int = 1,
    cost: dict[str, Decimal] | None = None,
    seconds: dict[str, float] | None = None,
) -> Experiment:
    """An experiment run to its end without a container, recorded as the worker records a trial.

    `verdict(agent, task, attempt_no)` says how each trial ended: True met every check, False missed the
    primary one, UNSCORED finished with no score for it, and None left no verdict at all (an
    infrastructure failure). `cost` and `seconds` are per agent name; an agent left out records no cost.
    """
    experiment = create_experiment(session, name, dataset.id, [agent.id for agent in agents], attempts)
    start_experiment(session, experiment.id)
    while (job := claim(session)) is not None:
        attempt = job.attempt
        agent, task = attempt.run.agent_config.name, attempt.task_version
        started = datetime.now(UTC) - timedelta(seconds=(seconds or {}).get(agent, 0.0))
        transition(session, Attempt, attempt.id, "running", started_at=started)
        result = verdict(agent, task.task_key, attempt.attempt_no)
        if result is None:
            record(session, job.id, TrialOutcome(), retry=False)
            continue
        rewards = {evaluator["id"]: 1.0 for evaluator in task.evaluators}
        if result is False:
            rewards[task.primary_evaluator] = 0.0
        elif result == UNSCORED:
            del rewards[task.primary_evaluator]
        record(session, job.id, TrialOutcome(rewards=rewards, cost_usd=(cost or {}).get(agent)))
    session.commit()
    session.expire_all()
    return session.get_one(Experiment, experiment.id)


def mixed_outcomes(session: Session, bench: DatasetVersion, agents: dict[str, AgentConfig]) -> Experiment:
    """Experiment `full` on the four-task dataset: oracle solves every task and fixture-wrong-fix none;
    nop misses two tasks, and its other two attempts were never graded (one unscored, one without a verdict)."""
    order = sorted(member.task_version.task_key for member in bench.members)

    def verdict(agent: str, task: str, _: int) -> bool | str | None:
        if agent != "nop":
            return agent == "oracle"
        return (False, False, UNSCORED, None)[order.index(task)]

    chosen = [agents[name] for name in ("oracle", "fixture-wrong-fix", "nop")]
    seconds = {"oracle": 30.0, "fixture-wrong-fix": 10.0, "nop": 20.0}
    return graded_experiment(session, bench, chosen, "full", verdict, seconds=seconds)


Rewards = dict[str, float] | None


def simulated_rewards(attempt: Attempt) -> dict[str, float]:
    """What the instructed simulated agent scores on this attempt, without a container.

    The run's instruction bundle names one of the task's controls, read by the same function the agent
    runs in its container, and the control's own `expect` says what the verifier gives it. The real
    thing is measured in tests/test_e2e_optimization.py.
    """
    task, bundle = attempt.task_version, attempt.run.instruction_bundle
    variant = instructed_decide.choose(bundle.content if bundle else "", task.task_key)
    rewards = {evaluator["id"]: 1.0 for evaluator in task.evaluators}
    if variant in (None, instructed_decide.NO_CHANGE):
        return {**rewards, task.primary_evaluator: 0.0}
    controls = json.loads((Path(task.path) / "controls/controls.json").read_text())["controls"]
    expect = next(control["expect"] for control in controls if control["id"] == variant)
    return {**rewards, **{name: float(score) for name, score in expect.items()}}


def run_queued(
    session: Session,
    rewards: Callable[[Attempt], Rewards] = simulated_rewards,
    cost: Callable[[Attempt], Decimal | None] = lambda _: None,
) -> int:
    """Record every queued job as the worker records a trial, without a container. Returns how many.

    `rewards` returning None is a trial that left no verdict (an infrastructure failure).
    """
    done = 0
    while (job := claim(session)) is not None:
        attempt = job.attempt
        transition(session, Attempt, attempt.id, "running", started_at=datetime.now(UTC))
        scores = rewards(attempt)
        if scores is None:
            record(session, job.id, TrialOutcome(), retry=False)
        else:
            record(session, job.id, TrialOutcome(rewards=scores, cost_usd=cost(attempt)))
        done += 1
    session.commit()
    session.expire_all()
    return done
