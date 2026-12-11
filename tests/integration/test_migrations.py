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


# --- 0041: kind 'lob' and `code` on document_legend_entries (scratch database, never the shared one)

ENTRY = (
    "INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, kind, mark, wording, evidence) "
    "SELECT gen_random_uuid(), document_id, 'GLOBAL', 1, :k, :m, 'w', 'e' FROM documents WHERE raw_hash = 'mig-raw'"
)


@pytest.fixture
def at_0040(settings: Settings):  # type: ignore[no-untyped-def]
    """The scratch database at 0040 with one document and one legend entry; yields (cfg, engine)."""
    recreate_database(settings, SCRATCH)
    cfg = alembic_config(settings.dsn(DbRole.OWNER, driver="psycopg", db=SCRATCH))
    command.upgrade(cfg, "0040")
    engine = create_engine(settings.admin_dsn(SCRATCH))  # superuser: seeds past RLS
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO sources_registry (source_id, tenant_id, source_type, status) "
                "VALUES (gen_random_uuid(), 'GLOBAL', 'upload', 'active')"
            )
        )
        c.execute(
            text(
                "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
                "revision, fetched_at) SELECT gen_random_uuid(), 'GLOBAL', source_id, 'mig-raw', "
                "'c', 1, now() FROM sources_registry"
            )
        )
        c.execute(text(ENTRY), {"k": "legend", "m": "*"})
    yield cfg, engine
    engine.dispose()


def one(engine: object, sql: str) -> object:
    with engine.connect() as c:  # type: ignore[attr-defined]
        return c.execute(text(sql)).scalar()


def insert_lob(engine: object) -> None:
    with engine.begin() as c:  # type: ignore[attr-defined]
        c.execute(text(ENTRY), {"k": "lob", "m": None})


def test_upgrade_0040_to_0041_keeps_a_legend_row_and_leaves_code_null(at_0040) -> None:  # type: ignore[no-untyped-def]
    cfg, engine = at_0040
    command.upgrade(cfg, "0041")
    assert one(engine, "SELECT count(*) FROM document_legend_entries") == 1
    assert (
        one(
            engine,
            "SELECT count(*) FROM document_legend_entries "
            "WHERE kind = 'legend' AND code IS NULL AND level IS NULL",
        )
        == 1
    )


def test_downgrade_0041_restores_0040_shape_when_no_lob_row_exists(at_0040) -> None:  # type: ignore[no-untyped-def]
    cfg, engine = at_0040
    command.upgrade(cfg, "0041")
    command.downgrade(cfg, "0040")
    assert (
        one(
            engine,
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = 'document_legend_entries' AND column_name = 'code'",
        )
        == 0
    )
    assert one(engine, "SELECT count(*) FROM pg_proc WHERE proname = 'confirm_lob_entry'") == 0
    assert one(engine, "SELECT count(*) FROM document_legend_entries") == 1
    with pytest.raises(Exception, match="kind_check"):
        insert_lob(engine)


def test_downgrade_is_refused_while_a_lob_row_exists(at_0040) -> None:  # type: ignore[no-untyped-def]
    cfg, engine = at_0040
    command.upgrade(cfg, "0041")
    insert_lob(engine)
    with pytest.raises(Exception, match="cannot downgrade 0041"):
        command.downgrade(cfg, "0040")
    assert one(engine, "SELECT count(*) FROM document_legend_entries WHERE kind = 'lob'") == 1
    assert one(engine, "SELECT version_num FROM alembic_version") == "0041"


def test_reupgrade_after_downgrade_drops_exactly_one_check_again(at_0040) -> None:  # type: ignore[no-untyped-def]
    cfg, engine = at_0040
    command.upgrade(cfg, "0041")
    command.downgrade(cfg, "0040")
    command.upgrade(cfg, "0041")
    insert_lob(engine)
    assert one(engine, "SELECT count(*) FROM document_legend_entries") == 2
    assert one(engine, "SELECT count(*) FROM pg_proc WHERE proname = 'confirm_lob_entry'") == 1
