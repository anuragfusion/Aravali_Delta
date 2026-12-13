"""Shared fixtures. Integration and isolation tests run against the compose Postgres and Redis.

They NEVER touch the dev database: PG_DB is forced to aravali_test, which is dropped and
recreated, migrated and seeded once per test session. All application access in the isolation
suite goes through the least-privileged app roles, because a suite run as owner proves nothing.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent


# Parallel test sessions (several agents or terminals) each need their own database, because a session
# drops and recreates its own. The name must still start with `aravali_test`: never the dev database.
TEST_DB = os.environ.get("ARAVALI_TEST_DB", "aravali_test")
if not TEST_DB.startswith("aravali_test"):
    raise RuntimeError("ARAVALI_TEST_DB must start with 'aravali_test'")


def _load_dev_env() -> None:
    for line in (ROOT / "ops" / "dev.env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key, value)
    os.environ["PG_DB"] = TEST_DB  # forced: never the dev database
    # forced off: a developer's `.env` turns the page reader on for the dev worker (ADR 0052), and
    # Settings reads `.env`; a test that wants the reader turns it on itself. 51 tests failed without this.
    os.environ["READER_INGEST_ENABLED"] = "false"


_load_dev_env()

from core.config.settings import DbRole, Settings, get_settings  # noqa: E402
from core.db import AsyncEngine, create_engine  # noqa: E402
from seeds.run import seed  # noqa: E402


def build_settings(**overrides: object) -> Settings:
    """Settings with dummy secrets and no environment: for pure unit tests."""
    base: dict[str, object] = {
        "pg_owner_password": "o",
        "pg_api_password": "a",
        "pg_tenant_password": "t",
        "pg_global_password": "g",
        "pg_service_password": "s",
        "redis_queue_url": "redis://localhost:1/0",
        "redis_cache_url": "redis://localhost:1/1",
        "litellm_url": "http://litellm.test",
        "litellm_master_key": "sk-test",
        "embedding_model": "test/embed-model",
    }
    return Settings(_env_file=None, **{**base, **overrides})  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


def recreate_database(settings: Settings, name: str) -> None:
    admin = create_sync_engine(settings.admin_dsn("postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {name} OWNER aravali_owner"))
    admin.dispose()
    ext = create_sync_engine(settings.admin_dsn(name), isolation_level="AUTOCOMMIT")
    with ext.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    ext.dispose()


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    if url:
        cfg.attributes["url"] = url
    return cfg


@pytest.fixture(scope="session")
def migrated_db(settings: Settings) -> str:
    recreate_database(settings, TEST_DB)
    command.upgrade(alembic_config(), "head")
    return TEST_DB


@pytest_asyncio.fixture(scope="session")
async def seeded_db(migrated_db: str) -> str:
    await seed()
    return migrated_db


@pytest_asyncio.fixture(scope="session")
async def engines(settings: Settings, seeded_db: str) -> AsyncIterator[dict[DbRole, AsyncEngine]]:
    made = {role: create_engine(settings, role, pool_size=3) for role in DbRole}
    yield made
    for engine in made.values():
        await engine.dispose()
