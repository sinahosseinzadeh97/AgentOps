"""The `aes` command line: migrations, seeding, building tasks, datasets, policies, comparing runs, instruction
bundles, the optimization loop, and the two processes."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import TypeAdapter
from sqlalchemy import select

from agenteval import bundles, cli_judging, metrics, optimization, rubrics, stats
from agenteval.agents import seed_agents
from agenteval.builder import BuildError, build_benchmark, spec_dirs
from agenteval.comparison import compare, resolve_run
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import session_scope
from agenteval.experiments import ExperimentError
from agenteval.guardian import PolicyError, add_policy, read_policy
from agenteval.models import AgentConfig, DatasetVersion, InstructionBundle, PolicyVersion, Repository
from agenteval.report import to_json, to_markdown
from agenteval.repos import RepoError, import_repository, profile_repository
from agenteval.states import InvalidTransition
from agenteval.tasks import (
    TaskError,
    create_dataset_version,
    freeze_dataset,
    import_task,
    unvalidated,
    verify_dataset,
)
from agenteval.validation import failures, validate_task


def _upgrade() -> int:
    from alembic import command
    from alembic.config import Config

    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    command.upgrade(config, "head")
    return 0


def _seed() -> int:
    with session_scope() as session:
        for agent in seed_agents(session):
            print(f"agent {agent.name} ({agent.kind}, {agent.verification})")
        for check, rubric in rubrics.ensure_rubrics(session).items():
            print(f"rubric {check} v{rubric.version}")
    return 0


def _latest(session, name: str) -> DatasetVersion:
    dataset = session.scalars(
        select(DatasetVersion)
        .where(DatasetVersion.name == name)
        .order_by(DatasetVersion.version.desc())
        .limit(1)
    ).first()
    if dataset is None:
        raise TaskError(f"no dataset named {name!r}")
    return dataset


def _dataset_import(tasks_dir: Path, name: str) -> int:
    task_dirs = sorted(path.parent for path in tasks_dir.glob("*/task.toml"))
    if not task_dirs:
        raise TaskError(f"no tasks found under {tasks_dir}")
    with session_scope() as session:
        versions = [import_task(session, task_dir, get_settings()) for task_dir in task_dirs]
        dataset = create_dataset_version(session, name, versions)
        print(f"dataset {dataset.name} v{dataset.version} (draft) with {len(versions)} task(s): {dataset.id}")
    return 0


def _dataset_freeze(name: str) -> int:
    with session_scope() as session:
        dataset = _latest(session, name)
        print(f"froze {dataset.name} v{dataset.version}: {freeze_dataset(session, dataset)}")
    return 0


def _dataset_verify(name: str | None) -> int:
    """Re-check the latest version of one dataset, or of every dataset: files, hash and validation evidence."""
    failed = 0
    with session_scope() as session:
        names = [name] if name else session.scalars(select(DatasetVersion.name).distinct()).all()
        if not names:
            raise TaskError("there is no dataset to verify")
        for dataset in (_latest(session, each) for each in sorted(names)):
            missing = [
                f"{task}: no passing validation of its current content"
                for task in unvalidated(session, dataset)
            ]
            problems = verify_dataset(dataset) + missing
            for problem in problems:
                print(f"PROBLEM {dataset.name} v{dataset.version}: {problem}")
            if not problems:
                print(f"{dataset.name} v{dataset.version} verified: {dataset.integrity_hash}")
            failed += bool(problems)
    return 1 if failed else 0


def _benchmark(name: str) -> Path:
    """A benchmark folder (specs/, tasks/ and its source repositories), by path or by name in this repository."""
    return Path(name) if Path(name).is_dir() else REPO_ROOT / name


def _tasks_build(benchmark: str, ids: list[str], everything: bool, check: bool) -> int:
    if bool(ids) == everything:
        raise BuildError("name the tasks to build, or pass --all")
    failed = 0
    for report in build_benchmark(_benchmark(benchmark), ids, check_reproducible=check):
        verdict = {None: "built", (): "built twice, identical content"}.get(report.differences)
        if verdict is None:
            failed += 1
            verdict = "NOT REPRODUCIBLE, differs in: " + ", ".join(report.differences or ())
        print(f"{report.id}: {verdict}")
    return 1 if failed else 0


def _tasks_validate(benchmark: str, ids: list[str], everything: bool) -> int:
    """Run the upstream check and controls on built tasks and record each verdict. Needs Docker."""
    if bool(ids) == everything:
        raise BuildError("name the tasks to validate, or pass --all")
    failed = 0
    for spec_dir in spec_dirs(_benchmark(benchmark), ids):
        with session_scope() as session:  # one transaction per task: a late failure keeps earlier evidence
            results = validate_task(session, _benchmark(benchmark) / "tasks" / spec_dir.name)
        for result in results:
            count = f" ({len(result.report['controls'])} controls)" if "controls" in result.report else ""
            print(f"{spec_dir.name}: {result.kind} {'ok' if result.ok else 'FAILED'}{count}")
            for failure in failures(result):
                print(f"  {failure}")
        failed += not all(result.ok for result in results) or len(results) < 2
    return 1 if failed else 0


def _repo_import(source: str, name: str | None) -> int:
    """Mirror a repository into the store, read-only, and print what its files say about it."""
    with session_scope() as session:
        repository = import_repository(session, source, name, get_settings())
        stored = profile_repository(session, repository)
        print(
            f"repository {repository.name} at {repository.head_commit or 'no commit'}: {repository.store_path}"
        )
        if stored:
            profile = stored.profile
            print("languages: " + ", ".join(language["name"] for language in profile["languages"]))
            print("test frameworks: " + ", ".join(entry["name"] for entry in profile["test_frameworks"]))
            print("test commands: " + "; ".join(entry["command"] for entry in profile["commands"]["test"]))
            print("instruction files: " + ", ".join(entry["path"] for entry in profile["instruction_files"]))
            print(f"fix-commit candidates: {len(stored.fix_candidates)}")
    return 0


def _repo_list() -> int:
    with session_scope() as session:
        for repository in session.scalars(select(Repository).order_by(Repository.name)):
            print(
                f"{repository.name}\t{repository.source_kind}\t{repository.head_commit}\t{repository.source}"
            )
    return 0


def _policy_add(path: Path) -> int:
    """Record a policy file. Unchanged content keeps its version; changed content becomes the next one."""
    with session_scope() as session:
        version = add_policy(session, read_policy(path))
        print(f"policy {version.name} v{version.version} for {version.repo}: {version.content_hash[:12]}")
    return 0


def _policy_list() -> int:
    with session_scope() as session:
        for version in session.scalars(
            select(PolicyVersion).order_by(PolicyVersion.name, PolicyVersion.version)
        ):
            print(
                f"{version.name}\tv{version.version}\t{version.repo}\t{len(version.content['rules'])} rules"
            )
    return 0


def _compare(references: list[str], metric: str, seed: int, as_json: bool) -> int:
    """Compare runs and print the report: Markdown to read, or the JSON the API returns."""
    with session_scope() as session:
        report = compare(session, [resolve_run(session, reference) for reference in references], metric, seed)
    print(
        json.dumps(to_json(report), indent=2) if as_json else to_markdown(report), end="\n" if as_json else ""
    )
    return 0


def _bundle_add(path: Path, name: str) -> int:
    """Record an instruction file. Unchanged content keeps its version; changed content becomes the next one."""
    with session_scope() as session:
        bundle = bundles.add_bundle(session, name, bundles.read_file(path))
        print(f"bundle {bundle.name} v{bundle.version} ({bundle.sha256[:12]}): {bundle.size_bytes} bytes")
    return 0


def _bundle_list() -> int:
    with session_scope() as session:
        statement = select(InstructionBundle).order_by(InstructionBundle.name, InstructionBundle.version)
        for bundle in session.scalars(statement):
            print(f"{bundle.name}\tv{bundle.version}\t{bundle.sha256[:12]}\t{bundle.size_bytes} bytes")
    return 0


def _newest_bundle(session, name: str) -> InstructionBundle:
    bundle = session.scalars(
        select(InstructionBundle)
        .where(InstructionBundle.name == name)
        .order_by(InstructionBundle.version.desc())
        .limit(1)
    ).first()
    if bundle is None:
        raise ExperimentError(
            "not_found", f"no instruction bundle is named {name!r}: record one with `aes bundle add`"
        )
    return bundle


def _session_text(view: optimization.SessionView) -> str:
    """A session for a terminal. A cost nobody recorded is written as unavailable, never as a number."""
    limits = view.limits
    kind = "SIMULATED" if view.simulated else "real"
    lines = [
        f"session {view.name}: {kind} agent {view.agent_name} on {view.dataset_name} v{view.dataset_version}"
        + f" ({view.development_tasks} development tasks, {view.held_out_tasks} held-out),"
        + f" {view.attempts_per_task} attempt(s) per task",
    ]
    if view.caveat:
        lines.append(f"  {view.caveat}")
    if limits.cost_usd is not None:
        cost = f"cost: {limits.cost_usd} USD recorded"
        cost += f", and {limits.cost_unrecorded} trials recorded none" if limits.cost_unrecorded else ""
    elif limits.cost_unrecorded:
        cost = f"cost: unavailable ({limits.cost_unrecorded} trials recorded none)"
    else:
        cost = "cost: unavailable (no trial has ended)"
    cost += f" of a budget of {limits.cost_budget_usd} USD" if limits.cost_budget_usd else ", no cost budget"
    allowed = limits.next_evaluation
    lines += [
        f"champion: candidate {view.champion_seq}",
        f"limits: iterations {limits.iterations_used} of {limits.max_iterations};"
        + f" trials {limits.attempts_used} of {limits.attempt_budget}; {cost}",
        "next evaluation: "
        + ("allowed" if allowed.allowed else f"refused ({allowed.code}): {allowed.reason}"),
    ]
    for candidate in view.candidates:
        bundle = candidate.bundle
        parts = [f"{candidate.source}, bundle {bundle.name} v{bundle.version} {bundle.sha256[:12]}"]
        if candidate.approved_by:
            parts.append(f"approved by {candidate.approved_by}")
        if candidate.development:
            found = candidate.development
            parts.append(f"development: {found.met} of {found.decided} solved ({found.state})")
        held = candidate.holdout
        if held.status == "available":
            where = (
                ""
                if held.dataset_look == held.look
                else f", look {held.dataset_look} on this dataset version"
            )
            parts.append(f"held-out: {held.met} of {held.decided} solved (look {held.look}{where})")
        else:
            parts.append(
                f"held-out: {held.status.replace('_', ' ')}" + (f" (look {held.look})" if held.look else "")
            )
        lines.append(f"candidate {candidate.seq}: {candidate.state}; " + "; ".join(parts))
        if candidate.decision and candidate.seq:
            lines += [f"    - {reason}" for reason in candidate.decision.reasons]
        if held.note:
            lines.append(f"    - held-out: {held.note}")
    lines.append(
        f"held-out looks: {view.holdout_looks} in this session, {view.holdout_looks_on_dataset} on this dataset version"
    )
    return "\n".join(lines)


_SESSION_JSON = TypeAdapter(optimization.SessionView)


def _show(session, session_id, as_json: bool = False) -> None:
    view = optimization.view(session, session_id)
    print(
        json.dumps(_SESSION_JSON.dump_python(view, mode="json"), indent=2) if as_json else _session_text(view)
    )


def _optimize(args: argparse.Namespace) -> int:
    """One step of an optimization session, then the session as it now stands."""
    with session_scope() as session:
        match args.action:
            case "start":
                agent = session.scalars(select(AgentConfig).where(AgentConfig.name == args.agent)).first()
                if agent is None:
                    raise ExperimentError("not_found", f"no agent is named {args.agent!r}")
                try:
                    cost = None if args.cost_budget is None else Decimal(args.cost_budget)
                except InvalidOperation:
                    raise ExperimentError("invalid_limit", f"{args.cost_budget!r} is not an amount") from None
                owner = optimization.start_session(
                    session, name=args.session, agent_config_id=agent.id,
                    dataset_version_id=_latest(session, args.dataset).id,
                    baseline_bundle_id=_newest_bundle(session, args.bundle).id, attempts_per_task=args.attempts,
                    max_iterations=args.max_iterations, attempt_budget=args.attempt_budget, cost_budget_usd=cost,
                    created_by=args.by,
                )  # fmt: skip
                _show(session, owner.id)
                return 0
            case "show":
                _show(session, optimization.find_session(session, args.session).id, args.as_json)
                return 0
            case "propose":
                owner = optimization.find_session(session, args.session)
                optimization.propose(
                    session,
                    owner.id,
                    content=bundles.read_file(args.file),
                    proposed_by=args.by,
                    note=args.note,
                )
                _show(session, owner.id)
                return 0
        candidate = optimization.find_candidate(session, args.session, args.seq)
        match args.action:
            case "approve":
                optimization.approve(session, candidate.id, args.by)
            case "reject":
                optimization.reject(session, candidate.id, args.by, args.reason)
            case "evaluate":
                optimization.evaluate(session, candidate.id)
            case "decide":
                optimization.decide(session, candidate.id)
            case _:
                optimization.rollback(session, candidate.session_id, candidate.id, args.by, args.reason)
        _show(session, candidate.session_id)
    return 0


def _api(port: int) -> int:
    import uvicorn

    uvicorn.run("agenteval.api:app", host="127.0.0.1", port=port)
    return 0


def _worker() -> int:
    from agenteval import worker

    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    return worker.run(stop=stop)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aes", description="AgentEval Studio")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("db", help="database migrations").add_argument("action", choices=["upgrade"])
    commands.add_parser("seed", help="record the built-in reference and fixture agents, and the rubrics")
    repo = commands.add_parser("repo", help="import repositories read-only and profile them").add_subparsers(
        dest="action", required=True
    )
    repo_import = repo.add_parser(
        "import", help="mirror a local folder or an https://github.com/owner/name address"
    )
    repo_import.add_argument("source")
    repo_import.add_argument("--name", help="defaults to the last part of the source")
    repo.add_parser("list", help="imported repositories")
    tasks = commands.add_parser("tasks", help="build tasks from specs").add_subparsers(
        dest="action", required=True
    )
    build = tasks.add_parser("build", help="generate <benchmark>/tasks/<id> from <benchmark>/specs/<id>")
    build.add_argument("benchmark", help="a benchmark folder, such as demo")
    build.add_argument("ids", nargs="*", help="task ids; omit and pass --all for every spec")
    build.add_argument("--all", action="store_true", dest="everything")
    validate = tasks.add_parser(
        "validate", help="run the upstream check and controls on built tasks (Docker)"
    )
    validate.add_argument("benchmark")
    validate.add_argument("ids", nargs="*")
    validate.add_argument("--all", action="store_true", dest="everything")
    build.add_argument(
        "--check-reproducible",
        action="store_true",
        help="build twice from two copies of the source and compare",
    )
    dataset = commands.add_parser("dataset", help="import, freeze and verify datasets").add_subparsers(
        dest="action", required=True
    )
    importer = dataset.add_parser("import", help="import every task under a folder into a new draft version")
    importer.add_argument("tasks_dir", type=Path)
    importer.add_argument("--name", required=True)
    dataset.add_parser("freeze", help="freeze the latest version").add_argument("name")
    verify = dataset.add_parser("verify", help="re-check files, hash and validation evidence")
    verify.add_argument("name", nargs="?")
    verify.add_argument(
        "--all", action="store_true", dest="everything", help="every dataset's latest version"
    )
    policy = commands.add_parser(
        "policy", help="architecture policies the Guardian applies to attempts"
    ).add_subparsers(dest="action", required=True)
    policy.add_parser("add", help="record a policy file as a new version").add_argument("path", type=Path)
    policy.add_parser("list", help="recorded policy versions")
    comparing = commands.add_parser(
        "compare", help="compare runs on the same frozen dataset version and attempt budget"
    )
    comparing.add_argument("runs", nargs="+", metavar="RUN", help="a run id, or experiment/agent")
    comparing.add_argument("--metric", default=metrics.SOLVED, choices=list(metrics.DEFINITIONS))
    comparing.add_argument(
        "--seed", type=int, default=stats.SEED, help="for the bootstrap; recorded in the report"
    )
    comparing.add_argument(
        "--json", action="store_true", dest="as_json", help="the report as JSON, not Markdown"
    )
    bundle = commands.add_parser(
        "bundle", help="instruction bundles: the instruction file an agent run is given"
    ).add_subparsers(dest="action", required=True)
    bundle_add = bundle.add_parser("add", help="record an instruction file as a new version")
    bundle_add.add_argument("path", type=Path)
    bundle_add.add_argument("--name", required=True)
    bundle.add_parser("list", help="recorded bundle versions")
    optimize = commands.add_parser(
        "optimize", help="the optimization loop: candidates, the gate, the sealed held-out split, the ledger"
    ).add_subparsers(dest="action", required=True)
    opening = optimize.add_parser("start", help="open a session and queue its baseline's development trials")
    opening.add_argument("session", help="a name for the session")
    opening.add_argument("--agent", required=True, help="an agent that takes an instruction file")
    opening.add_argument("--dataset", required=True, help="a dataset name; its latest version is used")
    opening.add_argument(
        "--bundle", required=True, help="the baseline bundle's name; its newest version is used"
    )
    opening.add_argument("--attempts", type=int, default=1, help="attempts per task")
    opening.add_argument("--max-iterations", type=int, required=True)
    opening.add_argument(
        "--attempt-budget", type=int, required=True, help="trials the session may queue in all"
    )
    opening.add_argument("--cost-budget", help="in USD; required for an agent that calls a model")
    opening.add_argument("--by", required=True, help="who opens the session")
    showing = optimize.add_parser("show", help="a session: limits, candidates, decisions, held-out looks")
    showing.add_argument("session")
    showing.add_argument("--json", action="store_true", dest="as_json", help="as the API returns it")
    proposing = optimize.add_parser("propose", help="put an instruction file forward as the next candidate")
    proposing.add_argument("session")
    proposing.add_argument("file", type=Path)
    proposing.add_argument("--by", required=True)
    proposing.add_argument("--note", default="")
    for action, text in (
        ("approve", "let a candidate be evaluated: nothing is spent on it before"),
        ("reject", "turn a candidate down before it is evaluated"),
        ("evaluate", "queue an approved candidate's development trials, if the limits allow"),
        ("decide", "put a candidate whose trials have ended to the gate"),
        ("rollback", "make an earlier champion the champion again"),
    ):
        step = optimize.add_parser(action, help=text)
        step.add_argument("session")
        step.add_argument("seq", type=int, help="the candidate's number; 0 is the baseline")
        if action in ("approve", "reject", "rollback"):
            step.add_argument("--by", required=True)
        if action in ("reject", "rollback"):
            step.add_argument("--reason", required=True)
    cli_judging.register(commands)
    commands.add_parser("api", help="run the control plane").add_argument("--port", type=int, default=8000)
    commands.add_parser("worker", help="run the worker")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        match args.command:
            case "db":
                return _upgrade()
            case "seed":
                return _seed()
            case "repo" if args.action == "import":
                return _repo_import(args.source, args.name)
            case "repo":
                return _repo_list()
            case "tasks" if args.action == "build":
                return _tasks_build(args.benchmark, args.ids, args.everything, args.check_reproducible)
            case "tasks":
                return _tasks_validate(args.benchmark, args.ids, args.everything)
            case "dataset" if args.action == "import":
                return _dataset_import(args.tasks_dir, args.name)
            case "dataset" if args.action == "freeze":
                return _dataset_freeze(args.name)
            case "dataset":
                if bool(args.name) == args.everything:
                    raise TaskError("name the dataset to verify, or pass --all")
                return _dataset_verify(args.name)
            case "policy" if args.action == "add":
                return _policy_add(args.path)
            case "policy":
                return _policy_list()
            case "compare":
                return _compare(args.runs, args.metric, args.seed, args.as_json)
            case "bundle" if args.action == "add":
                return _bundle_add(args.path, args.name)
            case "bundle":
                return _bundle_list()
            case "optimize":
                return _optimize(args)
            case "judge" | "consent" | "agent" | "audit":
                return cli_judging.run(args)
            case "api":
                return _api(args.port)
            case _:
                return _worker()
    except (TaskError, BuildError, RepoError, PolicyError) as problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    except ExperimentError as refused:  # its code is the rule that refused, so it is printed too
        print(f"error: {refused.code}: {refused.message}", file=sys.stderr)
        return 2
    except InvalidTransition as refused:
        print(f"error: invalid_state: {refused}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
