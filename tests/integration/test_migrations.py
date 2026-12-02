"""Migrations apply, reverse and re-apply on a scratch database (never the shared test DB)."""

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from core.config.settings import DbRole, Settings
from tests.conftest import alembic_config, recreate_database

pytestmark = pytest.mark.integration

SCRATCH = "aravali_mig"


def tables(settings: Settings) -> set[str]:
    engine = create_engine(settings.dsn(DbRole.OWNER, driver="psycopg", db=SCRATCH))
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename<>'alembic_version'"
            )
        )
        out = {r[0] for r in rows}
    engine.dispose()
    return out


def test_up_down_up(settings: Settings) -> None:
    recreate_database(settings, SCRATCH)
    cfg = alembic_config(settings.dsn(DbRole.OWNER, driver="psycopg", db=SCRATCH))
    command.upgrade(cfg, "head")
    first = tables(settings)
    assert {"tenants", "chunk_ledger", "vector_store", "ingestion_runs", "llm_spend"} <= first
    command.downgrade(cfg, "base")
    assert tables(settings) == set()
    command.upgrade(cfg, "head")
    assert tables(settings) == first
