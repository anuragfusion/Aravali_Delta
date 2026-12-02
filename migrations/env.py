"""Alembic runs as aravali_owner (sync psycopg). The application never uses this role."""

from alembic import context
from sqlalchemy import create_engine, pool

from core.config.settings import DbRole, get_settings

config = context.config


def run_migrations() -> None:
    url = config.attributes.get("url") or get_settings().dsn(DbRole.OWNER, driver="psycopg")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
