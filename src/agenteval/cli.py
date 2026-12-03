"""The `aes` command line: migrations, seeding, dataset import, and the two processes."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path

from sqlalchemy import select

from agenteval.agents import seed_agents
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import session_scope
from agenteval.models import DatasetVersion
from agenteval.tasks import TaskError, create_dataset_version, freeze_dataset, import_task, verify_dataset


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


def _dataset_verify(name: str) -> int:
    with session_scope() as session:
        dataset = _latest(session, name)
        problems = verify_dataset(dataset)
        for problem in problems:
            print(f"PROBLEM {problem}")
        if not problems:
            print(f"{dataset.name} v{dataset.version} verified: {dataset.integrity_hash}")
    return 1 if problems else 0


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
    commands.add_parser("seed", help="record the built-in reference and fixture agents")
    dataset = commands.add_parser("dataset", help="import, freeze and verify datasets").add_subparsers(
        dest="action", required=True
    )
    importer = dataset.add_parser("import", help="import every task under a folder into a new draft version")
    importer.add_argument("tasks_dir", type=Path)
    importer.add_argument("--name", required=True)
    dataset.add_parser("freeze", help="freeze the latest version").add_argument("name")
    dataset.add_parser("verify", help="re-check a version's files and hash").add_argument("name")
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
            case "dataset" if args.action == "import":
                return _dataset_import(args.tasks_dir, args.name)
            case "dataset" if args.action == "freeze":
                return _dataset_freeze(args.name)
            case "dataset":
                return _dataset_verify(args.name)
            case "api":
                return _api(args.port)
            case _:
                return _worker()
    except TaskError as problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
