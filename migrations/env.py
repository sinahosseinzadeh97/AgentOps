"""Alembic environment. The database URL comes from settings, never from alembic.ini."""

from alembic import context
from sqlalchemy import create_engine

from agenteval.config import get_settings
from agenteval.models import Base


def run_migrations() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
