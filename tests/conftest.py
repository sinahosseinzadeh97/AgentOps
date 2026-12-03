"""Test setup: a separate database and data directory, so tests never touch development data."""

import os
import tempfile

TEST_DATABASE = "aes_test"
os.environ["AES_DATABASE_URL"] = f"postgresql+psycopg://aes:aes@127.0.0.1:54329/{TEST_DATABASE}"
os.environ["AES_DATA_DIR"] = tempfile.mkdtemp(prefix="aes-test-")

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agenteval.agents import seed_agents
from agenteval.cli import main as aes
from agenteval.config import REPO_ROOT, get_settings
from agenteval.db import get_engine, session_scope
from agenteval.models import AgentConfig, DatasetVersion
from agenteval.tasks import create_dataset_version, freeze_dataset, import_task

DEMO_TASK = REPO_ROOT / "demo/tasks/ledgerly--tax-rounding-half-up"
TABLES = (
    "job, evaluator_result, attempt, run, experiment, agent_config, "
    "dataset_version_task, dataset_version, task_version"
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


@pytest.fixture
def session() -> Iterator[Session]:
    with session_scope() as active:
        yield active


@pytest.fixture
def frozen(session: Session) -> DatasetVersion:
    """The demo task imported into a frozen dataset version."""
    dataset = create_dataset_version(session, "demo", [import_task(session, DEMO_TASK, get_settings())])
    freeze_dataset(session, dataset)
    session.commit()
    return dataset


@pytest.fixture
def agents(session: Session) -> dict[str, AgentConfig]:
    found = {agent.name: agent for agent in seed_agents(session)}
    session.commit()
    return found
