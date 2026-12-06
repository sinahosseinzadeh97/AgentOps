"""Test setup: a separate database and data directory, so tests never touch development data."""

import os
import shutil
import socket
import tempfile
import threading
import time

TEST_DATABASE = "aes_test"
os.environ["AES_DATABASE_URL"] = f"postgresql+psycopg://aes:aes@127.0.0.1:54329/{TEST_DATABASE}"
os.environ["AES_DATA_DIR"] = tempfile.mkdtemp(prefix="aes-test-")
os.environ["AES_ALLOWED_HOSTS"] = "testserver,127.0.0.1,localhost"  # the test client's own host name

from collections.abc import Iterator

import pytest
import uvicorn
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agenteval.agents import seed_agents
from agenteval.api import app
from agenteval.cli import main as aes
from agenteval.config import REPO_ROOT, get_settings
from agenteval.consent import grant
from agenteval.db import get_engine, session_scope
from agenteval.judge_request import REPOSITORY_CONTENT
from agenteval.judges import ModelJudge, NoTransport
from agenteval.models import AgentConfig, DatasetVersion, TaskVersion
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task, record_validation
from agenteval.validation import KINDS, Validation

DEMO_TASK = REPO_ROOT / "demo/tasks/ledgerly--tax-rounding-half-up"
# The agents that need no instruction file: Harbor's two reference agents and the three patch fixtures.
PLAIN_AGENTS = ("oracle", "nop", "fixture-alt-fix", "fixture-wrong-fix", "fixture-regression")
TABLES = (
    "audit_log, judge_dry_run, human_override, judge_assessment, consent, rubric, "
    "ledger_entry, holdout_evaluation, champion_change, optimization_candidate, optimization_session, "
    "instruction_bundle, "
    "attempt_event, policy_violation, policy_evaluation, policy_version, failure_label, artifact, "
    "job, evaluator_result, attempt, run, experiment, agent_config, "
    "dataset_version_task, dataset_version, task_version, task_validation, repo_profile, repository"
)


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    """Create the test database once and migrate it. Needs `make up`."""
    admin_url = os.environ["AES_DATABASE_URL"].rsplit("/", 1)[0] + "/aes"
    with create_engine(admin_url, isolation_level="AUTOCOMMIT").connect() as admin:
        if not admin.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DATABASE}):
            admin.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    assert aes(["db", "upgrade"]) == 0


@pytest.fixture(autouse=True)
def clean(database: None) -> None:
    with get_engine().begin() as connection:
        connection.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    # Mirrors are named, not content-addressed, so a leftover would block the next test's import.
    shutil.rmtree(get_settings().repo_store, ignore_errors=True)
    # Artifacts belong to attempt rows that were just removed: what one test stored is not the next one's.
    shutil.rmtree(get_settings().artifact_store, ignore_errors=True)


LOOPBACK = ("127.0.0.1", "::1", "localhost")


@pytest.fixture(autouse=True)
def nothing_leaves(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Every test fails if a model judge's adapter is invoked, or if this process connects off this machine.

    Yields what was caught, for the one test that provokes it on purpose and then clears the list.
    """
    caught: list[str] = []

    def judge(self: ModelJudge, request: object) -> None:
        caught.append(f"{self.name} was asked to judge")
        raise NoTransport(self.name)

    connect = socket.socket.connect

    def local_only(self: socket.socket, address: object, *rest: object) -> object:
        if isinstance(address, tuple) and address[0] not in LOOPBACK:
            caught.append(f"a connection to {address[0]}")
            raise OSError(f"tests do not connect to {address[0]}")
        return connect(self, address, *rest)

    monkeypatch.setattr(ModelJudge, "judge", judge)
    monkeypatch.setattr(socket.socket, "connect", local_only)
    yield caught
    assert not caught, f"something tried to leave this machine: {caught}"


TEST_PROVIDER = "test-provider"  # where the stand-in "real" agents of the tests would send data


@pytest.fixture
def paid_approved(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Paid calls approved for one test. For stand-in agents whose trials are recorded without a container."""
    monkeypatch.setenv("AES_PAID_CALLS_APPROVED", "1")
    monkeypatch.setenv("AES_PAID_CALLS_CAP_USD", "100")  # an amount none of the stand-ins comes near
    monkeypatch.setenv("AES_WORKER_CONCURRENCY", "1")  # paid trials run one at a time
    get_settings.cache_clear()
    yield
    monkeypatch.delenv("AES_PAID_CALLS_APPROVED")
    monkeypatch.delenv("AES_PAID_CALLS_CAP_USD")
    monkeypatch.delenv("AES_WORKER_CONCURRENCY")
    get_settings.cache_clear()


@pytest.fixture
def real_allowed(paid_approved: None) -> None:
    """Consent and spend approval for the stand-in "real" agents: tests about something else need both."""
    with session_scope() as active:
        grant(active, TEST_PROVIDER, REPOSITORY_CONTENT, "the tests")


@pytest.fixture
def session() -> Iterator[Session]:
    with session_scope() as active:
        yield active


def approve(session: Session, task: TaskVersion) -> None:
    """Stand-in evidence that both checkers passed, for tests that are not about validation.

    The real checkers run in tests/test_validation.py; the gate itself is tested in tests/test_datasets.py.
    """
    for kind in KINDS:
        record_validation(session, task.task_key, Validation(kind, True, task.digest, {"stand_in": True}))


@pytest.fixture
def frozen(session: Session) -> DatasetVersion:
    """The demo task imported into a frozen dataset version."""
    task = import_task(session, DEMO_TASK, get_settings())
    approve(session, task)
    dataset = create_dataset_version(session, "demo", [task])
    freeze_dataset(session, dataset)
    session.commit()
    return dataset


@pytest.fixture
def bench(session: Session) -> DatasetVersion:
    """Four of the demo tasks in a frozen dataset version: enough tasks to pair two agents on."""
    task_dirs = sorted(path.parent for path in DEMO_TASK.parent.glob("*/task.toml"))[:4]
    tasks = [import_task(session, task_dir, get_settings()) for task_dir in task_dirs]
    for task in tasks:
        approve(session, task)
    dataset = create_dataset_version(session, "bench", tasks)
    freeze_dataset(session, dataset)
    session.commit()
    return dataset


@pytest.fixture
def benchmark(session: Session) -> DatasetVersion:
    """All eleven demo tasks in a frozen dataset version: seven development and four held-out."""
    task_dirs = sorted(path.parent for path in DEMO_TASK.parent.glob("*/task.toml"))
    tasks = [import_task(session, task_dir, get_settings()) for task_dir in task_dirs]
    for task in tasks:
        approve(session, task)
    dataset = create_dataset_version(session, "benchmark", tasks)
    freeze_dataset(session, dataset)
    session.commit()
    return dataset


@pytest.fixture
def agents(session: Session) -> dict[str, AgentConfig]:
    found = {agent.name: agent for agent in seed_agents(session)}
    session.commit()
    return found


@pytest.fixture
def served() -> Iterator[str]:
    """The real API on a local port, for tests that read a response while it is still being written."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < deadline, "the API did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=30)
