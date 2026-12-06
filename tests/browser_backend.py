"""The API on a database of its own with stand-in results, for the browser tests (`make browser`).

Nothing here runs a container or calls a model. Attempts are recorded the way the unit tests record them,
with the helpers of tests/trials.py, and a stand-in worker thread records whatever the pages queue. Real
trials are covered by `make e2e`: this only gives a browser something real to click through.

    uv run python tests/browser_backend.py     # serves http://127.0.0.1:8010 until stopped
"""

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

PORT = 8010
WEB_ORIGIN = "http://127.0.0.1:5183"  # where web/playwright.config.ts serves the page
DATABASE = "aes_browser"
os.environ["AES_CORS_ORIGINS"] = WEB_ORIGIN  # read when the app is built, which the imports below do
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]  # the test helpers, harbor_ext

import conftest

os.environ["AES_DATABASE_URL"] = f"postgresql+psycopg://aes:aes@127.0.0.1:54329/{DATABASE}"
os.environ["AES_DATA_DIR"] = tempfile.mkdtemp(prefix="aes-browser-")
os.environ["AES_ALLOWED_HOSTS"] = "127.0.0.1,localhost"

import trials
import uvicorn
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agenteval import db, optimization, rubrics
from agenteval.agents import seed_agents
from agenteval.api import app
from agenteval.bundles import add_bundle
from agenteval.cli import main as aes
from agenteval.config import get_settings
from agenteval.harbor import TrialOutcome
from agenteval.models import AgentConfig, Attempt, DatasetVersion, Job
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task
from agenteval.worker import record

for cached in (get_settings, db.get_engine, db._session_factory):
    cached.cache_clear()  # they were read once under the unit tests' settings


def prepare_database() -> None:
    """A migrated, empty database of this script's own. The unit tests' database is not touched."""
    admin = os.environ["AES_DATABASE_URL"].rsplit("/", 1)[0] + "/aes"
    with create_engine(admin, isolation_level="AUTOCOMMIT").connect() as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": DATABASE}):
            connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    assert aes(["db", "upgrade"]) == 0
    with db.get_engine().begin() as connection:
        connection.execute(text(f"TRUNCATE {conftest.TABLES} CASCADE"))


def dataset(session: Session, name: str, task_dirs: list[Path]) -> DatasetVersion:
    tasks = [import_task(session, task_dir, get_settings()) for task_dir in task_dirs]
    for task in tasks:
        conftest.approve(session, task)  # stand-in validation evidence, as in the unit tests
    version = create_dataset_version(session, name, tasks)
    freeze_dataset(session, version)
    session.commit()
    return version


def rewards(attempt: Attempt) -> dict[str, float]:
    """What the stand-in worker records: the reference passes, nop misses, a fixture gets its control's scores."""
    agent, task = attempt.run.agent_config, attempt.task_version
    full = {evaluator["id"]: 1.0 for evaluator in task.evaluators}
    if agent.name == "oracle":
        return full
    if agent.name == "nop":
        return {**full, task.primary_evaluator: 0.0}
    variant = agent.kwargs.get("variant")
    if variant:
        controls = json.loads((Path(task.path) / "controls/controls.json").read_text())["controls"]
        expect = next(control["expect"] for control in controls if control["id"] == variant)
        return {**full, **{name: float(score) for name, score in expect.items()}}
    return trials.simulated_rewards(attempt)  # the instructed simulated agent of the Optimization Lab


def keep(session: Session, job: Job, trial: Path) -> None:
    """Record one attempt with its evidence, as the worker does after a trial.

    No architecture policy is recorded here. The stand-in trials below leave no diff a policy could be
    applied to, and the gate treats a policy without a result as not recorded, which is never a pass.
    The recorded version is not the one the stand-in trajectory names (1), so that the page has a
    difference to flag.
    """
    evidence = trials.gather_evidence(session, job, trial)
    outcome = TrialOutcome(trial_dir=trial, rewards=trials.PASS, agent_version="2")
    record(session, job.id, outcome, evidence=evidence)
    session.commit()


def seed(session: Session, scratch: Path) -> None:
    agents: dict[str, AgentConfig] = {agent.name: agent for agent in seed_agents(session)}
    rubrics.ensure_rubrics(session)
    every = sorted(path.parent for path in conftest.DEMO_TASK.parent.glob("*/task.toml"))
    single = dataset(session, "demo", [conftest.DEMO_TASK])
    four = dataset(session, "bench", every[:4])
    eleven = dataset(session, "benchmark", every)

    # One clean attempt and one that showed secrets, each with stored evidence, on the one-task dataset.
    clean = trials.write_trial(
        scratch / "clean", trajectory=trials.trajectory(), diff=trials.diff_adding("ROUNDING = ROUND_HALF_EVEN"),
        facts=trials.facts(), output="OK",
    )  # fmt: skip
    keep(session, trials.running_job(session, single, agents, "fixture-alt-fix"), clean)
    keep(
        session,
        trials.running_job(session, single, agents, "fixture-wrong-fix"),
        trials.leaky_trial(scratch / "leaky"),
    )
    # Three runs on four tasks, to compare.
    trials.mixed_outcomes(session, four, agents)
    # A session of the Optimization Lab whose baseline has run and solved nothing.
    baseline = add_bundle(session, "lab-instructions", "sim: default = wrong-fix\n")
    optimization.start_session(
        session, name="lab", agent_config_id=agents["sim-instructed"].id, dataset_version_id=eleven.id,
        baseline_bundle_id=baseline.id, max_iterations=3, attempt_budget=60, created_by="browser-tests",
    )  # fmt: skip
    session.commit()
    trials.run_queued(session)


def stand_in_worker(stop: threading.Event) -> None:
    """Records queued trials without a container, so a page that starts something sees it end."""
    while not stop.wait(0.3):
        with db.session_scope() as session:
            trials.run_queued(session, rewards=rewards)


def main() -> None:
    prepare_database()
    with db.session_scope() as session, tempfile.TemporaryDirectory(prefix="aes-browser-trials-") as scratch:
        seed(session, Path(scratch))
    stop = threading.Event()
    threading.Thread(target=stand_in_worker, args=(stop,), daemon=True).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
