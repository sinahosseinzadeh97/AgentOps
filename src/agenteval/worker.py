"""The worker: the only process that talks to Docker.

One worker runs at a time (a Postgres advisory lock). On start it recovers every job a
previous worker left running: it stops the orphaned Harbor process, keeps a result that
was already written, and requeues the rest under a new try number. A trial is therefore
never executed twice for the same try, and a finished trial is never run again.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from agenteval import evidence as evidence_store
from agenteval.agents import BUNDLE_MARK, TASK_PREFIX
from agenteval.config import Settings, get_settings
from agenteval.consent import can_reach_model, clear_agent
from agenteval.db import get_engine, session_scope
from agenteval.evidence import Evidence
from agenteval.experiments import ExperimentError, roll_up
from agenteval.guardian import Policy, PolicyError, load_policy, policies_for
from agenteval.harbor import (
    INSTALL_HOSTS,
    POLICY,
    HarborRunner,
    TrialOutcome,
    TrialSpec,
    network_enforcement,
    network_phases,
)
from agenteval.metrics import JUDGES
from agenteval.models import AgentConfig, Attempt, AttemptEvent, EvaluatorResult, Experiment, Job, Run
from agenteval.queue import claim, enqueue
from agenteval.redaction import LOGIN_FILES, credential_values, redact_text
from agenteval.states import transition, try_transition
from agenteval.tasks import dir_digest

WORKER_LOCK_KEY = 4_157_208_151  # identifies the single-worker advisory lock
MAX_TRIES = 3
POLL_SECONDS = 1.0
EARLIEST_EVENT_YEAR, LATEST_EVENT_YEAR = 2020, 2100  # a time outside these is not a trial's
# What Harbor's lifecycle plugin may report. Anything else in its file is ignored.
HARBOR_EVENTS = frozenset(
    {"start", "environment-start", "agent-start", "agent-end", "verification-start", "end", "cancel"}
)

log = logging.getLogger("agenteval.worker")


def _now() -> datetime:
    return datetime.now(UTC)


def job_name(attempt_id: uuid.UUID, try_no: int) -> str:
    """Harbor resumes an existing job folder, so every try gets its own name."""
    return f"{attempt_id}-t{try_no}"


def _resolve(task_dir: Path, value: Any) -> Any:
    """Turn a `task:` kwarg into an absolute path, refusing anything outside the task."""
    if not (isinstance(value, str) and value.startswith(TASK_PREFIX)):
        return value
    path = (task_dir / value.removeprefix(TASK_PREFIX)).resolve()
    if not path.is_relative_to(task_dir.resolve()) or not path.is_file():
        raise ValueError(f"{value} is not a file inside the task")
    return str(path)


def write_instructions(settings: Settings, attempt: Attempt, try_no: int) -> Path | None:
    """The run's instruction bundle as a file for this try, or None when the run has none.

    Written byte for byte from the stored row into the jobs folder, which no container mounts; the agent
    copies it into its trial. The host writes this text and never reads it: it is not ours to interpret.
    """
    bundle = attempt.run.instruction_bundle
    if bundle is None:
        return None
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    path = settings.jobs_dir / f"{job_name(attempt.id, try_no)}.instructions.md"
    path.write_bytes(bundle.content.encode("utf-8"))
    return path


# Where Harbor reads a policy from: [environment] is what the container starts with, and holds while the
# agent is set up and between phases; [agent] and [verifier] are those two phases.
POLICY_TABLES = ("environment", "agent", "verifier")


def _closed(config: str, table: str) -> str:
    """`config` with `network_mode = "no-network"` in `[table]`. ValueError when that cannot be had."""
    declared = tomllib.loads(config).get(table, {})
    if not isinstance(declared, dict) or "network_mode" not in declared:
        line = f'network_mode = "{POLICY}"'
        header = re.compile(rf"^\[{table}\][ \t]*$", re.MULTILINE)
        config, placed = header.subn(lambda found: f"{found.group(0)}\n{line}", config, count=1)
        if not placed:
            if declared:
                raise ValueError(f"the network policy of [{table}] cannot be set in this task.toml")
            config += f"\n[{table}]\n{line}\n"
    applied = tomllib.loads(config).get(table)
    mode = applied.get("network_mode") if isinstance(applied, dict) else None
    if mode is None:  # the line landed somewhere that is not the table
        raise ValueError(f"the network policy of [{table}] cannot be set in this task.toml")
    if mode != POLICY or "allowed_hosts" in applied:
        asked = f"asks for {mode!r}" if mode != POLICY else "lists hosts of its own"
        raise ValueError(
            f"an agent that needs the network runs only under {POLICY!r} in every phase: "
            f"the task {asked} in [{table}]"
        )
    return config


def under_policy(config: str) -> str:
    """A task.toml whose every phase runs under Harbor's `no-network` policy. ValueError when it cannot.

    Setup, the agent and the verifier: with any of them left open, the container reaches this machine's
    API in that phase, and a process the agent left behind reaches it between phases (measured in
    spikes/host_api_reach.sh). Nothing else is accepted for an agent that needs the network. A task's
    own allow-list could name this machine, a policy set per step overrides these, and a verifier in a
    container of its own starts on that container's network: a task with any of them is not launched.
    """
    task = tomllib.loads(config)
    if "steps" in task:
        raise ValueError("a task with steps sets its network policy per step, which is not supported here")
    verifier = task.get("verifier")
    if isinstance(verifier, dict) and (
        "environment" in verifier or verifier.get("environment_mode", "shared") != "shared"
    ):
        raise ValueError("a task whose verifier runs in an environment of its own is not supported here")
    for table in POLICY_TABLES:
        config = _closed(config, table)
    return config


def restricted_task(settings: Settings, attempt: Attempt, try_no: int) -> Path:
    """A copy of the stored task whose every phase runs under Harbor's own network policy.

    For an agent that needs its model's host. Harbor allows that host by itself in the agent's phase
    once a policy is set; with none, the trial is on an open network and reaches this machine's API
    through `host.docker.internal`. The stored task is not touched: its digest was checked just before,
    and the copy differs from it by one line in each of three tables.

    ValueError when the policy cannot be put into the task. Such a trial is not launched.
    """
    source = Path(attempt.task_version.path)
    target = settings.jobs_dir / f"{job_name(attempt.id, try_no)}.task" / source.name
    shutil.copytree(source, target, dirs_exist_ok=True)
    config = target / "task.toml"
    config.write_text(under_policy(config.read_text()))
    return target


def launch_problem(session: Session, agent: AgentConfig) -> str | None:
    """Why this agent may not be launched now, or None. A consent can be revoked after a trial was queued."""
    try:
        clear_agent(session, agent)
    except ExperimentError as refused:
        return f"{refused.code}: {refused.message}"
    if agent.kind == "real" and agent.harbor_agent not in INSTALL_HOSTS:
        # Setup is closed to every other host. A failed install would be a launched paid trial without a cost.
        return (
            f"nobody has measured what Harbor's install of {agent.harbor_agent} downloads from: run "
            "spikes/agent_install.sh and add its hosts to harbor.INSTALL_HOSTS"
        )
    if agent.credential_env and not os.environ.get(agent.credential_env):
        return f"the credential variable {agent.credential_env} is not set for the worker"
    if agent.credential_env in LOGIN_FILES and not Path(os.environ[agent.credential_env]).is_file():
        return f"the login file named by {agent.credential_env} does not exist"
    if can_reach_model(agent) and get_settings().worker_concurrency != 1:
        # With two slots a second paid trial is launched before the first has recorded what it cost.
        return (
            "paid trials run one at a time, so that each launch sees what the one before cost: "
            "set AES_WORKER_CONCURRENCY=1"
        )
    return None


def build_spec(attempt: Attempt, try_no: int, instructions: Path | None = None, run_dir: Path | None = None) -> TrialSpec:  # fmt: skip
    """How to run this try. `instructions` is the run's bundle as a file, for an agent that takes one.

    `run_dir` is the folder Harbor is given when it is not the stored task itself (`restricted_task`).
    """
    task_dir = Path(attempt.task_version.path)
    agent = attempt.run.agent_config
    kwargs = {}
    for key, value in agent.kwargs.items():
        if value == BUNDLE_MARK:
            if instructions is not None:
                kwargs[key] = str(instructions)
            continue  # a run without a bundle: the agent works without an instruction file
        kwargs[key] = _resolve(task_dir, value)
    return TrialSpec(
        task_dir=run_dir or task_dir,
        job_name=job_name(attempt.id, try_no),
        agent=agent.harbor_agent,
        model=agent.model,
        agent_kwargs=kwargs,
        needs_network=agent.needs_network,
        credential_env=agent.credential_env,
    )


def task_problem(attempt: Attempt) -> str | None:
    """Why this attempt's stored task can no longer be trusted, or None. Checked right before launch."""
    task = attempt.task_version
    path = Path(task.path)
    if not path.is_dir():
        return f"{task.task_key}: stored files are missing"
    if dir_digest(path) != task.digest:
        return f"{task.task_key}: stored files no longer match their recorded digest"
    return None


def _lock(session: Session, job_id: uuid.UUID) -> tuple[Job, Attempt]:
    """Lock the experiment, then the attempt: the order every other writer takes them in.

    The experiment lock makes slots that finish together take turns, so the last one sees the
    others' committed states and closes the experiment. The attempt lock means a cancel cannot
    land between reading the attempt and requeueing it.
    """
    job = session.get_one(Job, job_id)
    experiment_id = session.scalar(
        select(Run.experiment_id).join(Attempt, Attempt.run_id == Run.id).where(Attempt.id == job.attempt_id)
    )
    session.execute(select(Experiment.id).where(Experiment.id == experiment_id).with_for_update())
    attempt = session.execute(
        select(Attempt)
        .where(Attempt.id == job.attempt_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    return job, attempt


def emit(session: Session, attempt_id: uuid.UUID, try_no: int, event: str, at: datetime) -> None:
    """Record one lifecycle event. Each happens once per try, so repeating it changes nothing."""
    session.execute(
        insert(AttemptEvent)
        .values(attempt_id=attempt_id, try_no=try_no, event=event, at=at)
        .on_conflict_do_nothing()
    )


def _keep_evidence(session: Session, attempt: Attempt, evidence: Evidence | None, *, state: str,
                   scores: dict[str, float | None], exception_type: str | None, error: str | None) -> None:  # fmt: skip
    """Store an ended attempt's evidence in a savepoint: a failure here must not cost the result itself."""
    try:
        with session.begin_nested():
            evidence_store.store(
                session, attempt, evidence or Evidence(), state=state, scores=scores,
                exception_type=exception_type, error=error,
            )  # fmt: skip
    except Exception:
        log.exception("the evidence of attempt %s could not be stored; its result is kept", attempt.id)
        if evidence:
            evidence.discard()


def record(session: Session, job_id: uuid.UUID, outcome: TrialOutcome, *, cancelled: bool = False,
           error: str | None = None, retry: bool = True, evidence: Evidence | None = None) -> None:  # fmt: skip
    """Store what a try produced and move the attempt, the job and the experiment on, in one transaction.

    `retry=False` is for failures no retry can fix, such as task files that changed. `evidence` is kept
    only when the attempt ends here; a try that is cancelled or tried again leaves none.
    """
    job, attempt = _lock(session, job_id)
    now = _now()
    ended: str | None = None
    scores: dict[str, float | None] = {}
    if cancelled or attempt.cancel_requested:
        try_transition(session, Attempt, attempt.id, "cancelled", finished_at=now)
        transition(session, Job, job.id, "cancelled", finished_at=now)
        emit(session, attempt.id, job.try_no, "cancelled", now)
    elif outcome.rewards is not None:
        session.execute(delete(EvaluatorResult).where(EvaluatorResult.attempt_id == attempt.id))
        for evaluator in attempt.task_version.evaluators:
            if evaluator["id"] in JUDGES:
                continue  # a judged check is scored by a judge: a verifier's number for it is never kept
            score = scores[evaluator["id"]] = outcome.rewards.get(evaluator["id"])
            status = "scored" if score is not None else "missing"
            session.add(
                EvaluatorResult(
                    attempt_id=attempt.id, evaluator_id=evaluator["id"], score=score, status=status
                )
            )
        transition(
            session, Attempt, attempt.id, "finished", finished_at=now, exception_type=outcome.exception_type,
            trial_dir=str(outcome.trial_dir), n_input_tokens=outcome.n_input_tokens,
            n_cache_tokens=outcome.n_cache_tokens, n_output_tokens=outcome.n_output_tokens, cost_usd=outcome.cost_usd,
            agent_version=outcome.agent_version,
        )  # fmt: skip
        transition(session, Job, job.id, "succeeded", finished_at=now)
        ended, reason = "finished", None
    else:
        # An exception's text can quote anything, so it is redacted like the evidence it will sit beside.
        reason = error or outcome.exception_type or "the trial produced no verifier result"
        reason = redact_text(reason, credential_values(os.environ))[0]
        # The job must leave the live states before a new one can be queued for the same attempt.
        transition(session, Job, job.id, "failed", finished_at=now, error=reason)
        next_try = job.try_no + 1
        if retry and next_try < MAX_TRIES:
            try_transition(session, Attempt, attempt.id, "pending")  # already pending if it never started
            session.execute(update(Attempt).where(Attempt.id == attempt.id).values(try_no=next_try))
            if not enqueue(session, attempt.id, next_try):
                raise RuntimeError(f"could not queue try {next_try} of attempt {attempt.id}")
            emit(session, attempt.id, job.try_no, "requeued", now)
        elif try_transition(
            session,
            Attempt,
            attempt.id,
            "infra_failed",
            finished_at=now,
            exception_type=outcome.exception_type,
            agent_version=outcome.agent_version,
        ):
            ended = "infra_failed"
    if ended:
        emit(session, attempt.id, job.try_no, ended, now)
        _keep_evidence(
            session, attempt, evidence, state=ended, scores=scores, exception_type=outcome.exception_type,
            error=reason,
        )  # fmt: skip
    elif evidence:
        evidence.discard()
    roll_up(session, attempt.run.experiment_id)  # safe: this transaction holds the experiment lock


def _readable(content: dict[str, Any]) -> Policy | None:
    """A recorded policy, or None when this version of the code no longer accepts it."""
    try:
        return load_policy(content)
    except PolicyError:
        return None


def gather(settings: Settings, job_id: uuid.UUID, outcome: TrialOutcome) -> Evidence | None:
    """Collect what a try left behind, when the attempt can end on it. Never raises.

    A result must not be lost to its own evidence, so anything that goes wrong here is logged and the
    attempt is recorded without evidence, which the API then reports as not collected.
    """
    try:
        with session_scope() as session:
            job = session.get_one(Job, job_id)
            if outcome.rewards is None and job.try_no + 1 < MAX_TRIES:
                return None  # this try will be repeated; the last one leaves the evidence
            task = job.attempt.task_version
            policies = [
                (version.id, _readable(version.content))
                for version in policies_for(session, task.meta.get("repo", ""))
            ]
            task_dir, start, attempt_id, try_no = (
                Path(task.path),
                task.meta.get("start_commit"),
                job.attempt_id,
                job.try_no,
            )
        return evidence_store.collect(
            outcome.trial_dir, task_dir, start, attempt_id, try_no, policies, settings
        )
    except Exception:
        log.exception(
            "the evidence of job %s could not be collected; its result is recorded without it", job_id
        )
        return None


def relay_events(attempt_id: uuid.UUID, try_no: int, path: Path, offset: int) -> int:
    """Copy the lifecycle lines Harbor's plugin has written since `offset` into the database.

    Returns the offset to continue from. Never raises: a monitor that cannot be read or stored must
    not stop the trial it watches. A line that is not a known event is skipped.
    """
    try:
        with path.open("rb") as written:
            written.seek(offset)
            chunk = written.read()
        complete = chunk[: chunk.rfind(b"\n") + 1]  # a line still being written waits for the next call
        events = []
        for line in complete.splitlines():
            try:
                entry = json.loads(line)
                event, at = entry["event"], datetime.fromisoformat(entry["at"])
            except (ValueError, TypeError, KeyError):
                continue
            if event in HARBOR_EVENTS and EARLIEST_EVENT_YEAR <= at.year <= LATEST_EVENT_YEAR:
                events.append((event, at))
        if events:
            with session_scope() as session:
                for event, at in events:
                    emit(session, attempt_id, try_no, event, at)
        return offset + len(complete)
    except FileNotFoundError:
        return offset  # Harbor has not started the trial yet
    except Exception:
        log.warning("could not relay lifecycle events from %s", path, exc_info=True)
        return offset


def _cancel_requested(attempt_id: uuid.UUID) -> bool:
    with session_scope() as session:
        return bool(session.scalar(select(Attempt.cancel_requested).where(Attempt.id == attempt_id)))


def execute(runner: HarborRunner, job_id: uuid.UUID) -> None:
    """Run one claimed job to the end: launch Harbor, watch for cancellation, record the outcome."""
    with session_scope() as session:
        job = session.get_one(Job, job_id)
        attempt = job.attempt
        attempt_id, try_no = attempt.id, job.try_no
        agent = attempt.run.agent_config
        problem = task_problem(attempt) or launch_problem(session, agent)
        spec = None
        if problem is None:
            try:
                instructions = write_instructions(runner.settings, attempt, job.try_no)
                run_dir = (
                    restricted_task(runner.settings, attempt, job.try_no) if agent.needs_network else None
                )
                spec = build_spec(attempt, job.try_no, instructions, run_dir)
            except (ValueError, OSError) as invalid:
                problem = str(invalid)
        started = try_transition(
            session,
            Attempt,
            attempt_id,
            "running",
            started_at=_now(),
            network_enforcement=network_enforcement(spec) if spec else None,
            network_phases=network_phases(spec) if spec else None,
            exception_type=None,
        )
        if not started:  # cancelled between queueing and now
            transition(session, Job, job_id, "cancelled", finished_at=_now())
            return
        if spec is None:  # changed task files or a bad agent configuration: a retry cannot fix either
            record(session, job_id, TrialOutcome(), error=problem, retry=False)
            return
    if _cancel_requested(attempt_id):  # a cancel that arrived just after the commit above: launch nothing
        with session_scope() as session:
            record(session, job_id, TrialOutcome(), cancelled=True)
        return

    process = runner.launch(spec)
    cancelled = False
    events, relayed = runner.events_path(spec.job_name), 0
    try:
        with session_scope() as session:
            session.execute(update(Job).where(Job.id == job_id).values(harbor_pid=process.pid))
        while process.poll() is None:
            time.sleep(POLL_SECONDS)
            relayed = relay_events(attempt_id, try_no, events, relayed)
            if not cancelled and _cancel_requested(attempt_id):
                runner.stop(spec.job_name)
                cancelled = True
    except BaseException:
        # Never leave Harbor running behind a failed slot: the attempt may be retried.
        runner.stop(spec.job_name)
        process.wait()
        runner.remove_leftovers(spec.job_name)
        raise

    relay_events(attempt_id, try_no, events, relayed)
    outcome = runner.collect(spec.job_name)
    evidence = None if cancelled else gather(runner.settings, job_id, outcome)
    with session_scope() as session:
        record(session, job_id, outcome, cancelled=cancelled, evidence=evidence)
    runner.remove_leftovers(spec.job_name)  # only after the result is safely stored; best effort


def reconcile(runner: HarborRunner) -> int:
    """Recover jobs a previous worker left running. Safe because only one worker can hold the lock."""
    with session_scope() as session:
        orphans = [
            (job.id, job.attempt_id, job.try_no, job_name(job.attempt_id, job.try_no))
            for job in session.scalars(select(Job).where(Job.state == "running"))
        ]
    for job_id, attempt_id, try_no, name in orphans:
        runner.stop(name)  # found by its job name, so a missing or reused pid does not matter
        relay_events(
            attempt_id, try_no, runner.events_path(name), 0
        )  # from the start: repeats change nothing
        outcome = runner.collect(name)
        evidence = gather(runner.settings, job_id, outcome)
        with session_scope() as session:
            record(
                session,
                job_id,
                outcome,
                error="the worker stopped while this trial was running",
                evidence=evidence,
            )
        runner.remove_leftovers(name)
    return len(orphans)


def _record_failure(job_id: uuid.UUID | None, problem: Exception) -> None:
    if job_id is None:
        return
    try:
        with session_scope() as session:
            if session.scalar(select(Job.state).where(Job.id == job_id)) == "running":
                record(session, job_id, TrialOutcome(), error=f"worker error: {problem}")
    except Exception:
        log.exception("could not record the failure of job %s; the next worker start will recover it", job_id)


def _loop(runner: HarborRunner, stop: threading.Event) -> None:
    """One slot. Nothing that goes wrong with a job or the database may end it."""
    while not stop.is_set():
        job_id = None
        try:
            with session_scope() as session:
                job = claim(session)
                job_id = job.id if job else None
            if job_id is None:
                stop.wait(POLL_SECONDS)
                continue
            execute(runner, job_id)
        except Exception as problem:
            log.exception("slot error while handling job %s", job_id)
            _record_failure(job_id, problem)
            stop.wait(POLL_SECONDS)


def run(settings: Settings | None = None, stop: threading.Event | None = None) -> int:
    """Run until `stop` is set. Returns 1 when another worker already holds the lock."""
    settings = settings or get_settings()
    stop = stop or threading.Event()
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    with get_engine().connect() as lock:
        acquired = lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": WORKER_LOCK_KEY})
        lock.commit()  # a session-level advisory lock outlives the transaction
        if not acquired:
            log.error("another worker is already running")
            return 1
        try:
            runner = HarborRunner(settings)
            log.info("recovered %d interrupted job(s)", reconcile(runner))
            threads = [
                threading.Thread(target=_loop, args=(runner, stop), daemon=True)
                for _ in range(settings.worker_concurrency)
            ]
            for thread in threads:
                thread.start()
            log.info("worker started with %d slot(s)", len(threads))
            while not stop.wait(0.5):
                pass
            for thread in threads:  # each slot finishes the trial it is running
                thread.join()
        finally:
            # The lock belongs to the connection, and a pooled connection stays open after this
            # block: without an explicit unlock a stopped worker would keep every later one out.
            lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": WORKER_LOCK_KEY})
            lock.commit()
    return 0
