"""The schema enforces the invariants itself, so a bug in application code cannot violate them."""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from core.config.settings import DbRole
from core.db import plain_session
from core.models.ids import uuid7
from tests.factories import (
    GLOBAL,
    make_chain,
    make_chunk,
    make_document,
    make_source,
    make_tenant,
    utcnow,
)

pytestmark = pytest.mark.integration

Engines = dict[DbRole, AsyncEngine]

# Tables with no tenant_id: shared reference data. tenant_groups has none by design (a group spans
# tenants); it is service-only by grant, asserted below. reader_replies holds replies for GLOBAL
# documents only and no agency role has a grant on it (ADR 0051). legend_entry_codes hangs off a
# GLOBAL-only legend entry (CHECK there) and no agency role has a grant on it (migration 0043).
# reader_reply_discards holds replies moved out of reader_replies, so the same holds (migration 0045).
NO_TENANT_COLUMN = {
    "alembic_version",
    "carrier_groups",
    "carrier_programs",
    "carriers",
    "class_codes",
    "concept_edges",
    "concepts",
    "jurisdiction_line_rules",
    "jurisdictions",
    "legend_entry_codes",
    "lines_of_business",
    "reader_replies",
    "reader_reply_discards",
    "tenant_groups",
}


async def rows(engines: Engines, sql: str, **params: Any) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), params)).all())


@pytest_asyncio.fixture
async def tenant(engines: Engines) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_tenant(s)


async def test_no_tenant_id_column_has_a_default(engines: Engines) -> None:
    """A default would let a forgotten tenant_id silently become someone's data."""
    found = await rows(
        engines,
        "SELECT c.table_name FROM information_schema.columns c "
        "WHERE c.table_schema='public' AND c.column_name='tenant_id' AND c.column_default IS NOT NULL",
    )
    assert found == []


async def test_every_table_with_a_tenant_id_has_rls_enabled_and_forced(engines: Engines) -> None:
    found = await rows(
        engines,
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
               EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                       AND a.attname = 'tenant_id' AND NOT a.attisdropped)
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'
        """,
    )
    with_col = {r[0] for r in found if r[3]}
    without = {r[0] for r in found if not r[3]}
    assert without == NO_TENANT_COLUMN, (
        "a new table without tenant_id must be added here on purpose"
    )
    assert all(r[1] and r[2] for r in found if r[3]), "RLS must be ENABLE and FORCE"
    assert {"chunk_ledger", "vector_store", "sop_rules", "llm_spend"} <= with_col


async def test_tenant_groups_is_service_only(engines: Engines) -> None:
    found = await rows(
        engines,
        "SELECT grantee FROM information_schema.role_table_grants "
        "WHERE table_name='tenant_groups' AND grantee LIKE 'aravali\\_%'",
    )
    assert {r[0] for r in found} <= {"aravali_service"}


async def test_tenant_id_columns_use_the_checked_domain(engines: Engines) -> None:
    bad = await rows(
        engines,
        "SELECT table_name FROM information_schema.columns WHERE table_schema='public' "
        "AND column_name='tenant_id' AND domain_name IS DISTINCT FROM 'tenant_id_t' "
        "AND table_name NOT IN ('tenants')",
    )
    assert bad == []


async def test_global_tenant_row_is_reserved_and_present(engines: Engines) -> None:
    assert await rows(engines, "SELECT 1 FROM tenants WHERE tenant_id = 'GLOBAL'")


async def test_ingestion_run_queue_must_match_tenant(engines: Engines, tenant: str) -> None:
    async def insert(tid: str, queue: str) -> None:
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO ingestion_runs (run_id, tenant_id, queue, outcome, trace_id, created_at,"
                    " source_object_key) VALUES (:r, :t, :q, 'pending', :tr, now(), 'runs/x')"
                ),
                {"r": uuid7(), "t": tid, "q": queue, "tr": uuid7()},
            )

    await insert(tenant, "tenant-ingest")
    await insert(GLOBAL, "global-ingest")
    for tid, queue in ((tenant, "global-ingest"), (GLOBAL, "tenant-ingest")):
        with pytest.raises(IntegrityError):
            await insert(tid, queue)


@pytest.mark.parametrize("mode", ["unknown", "varies_unspecified"])
async def test_unknown_jurisdiction_never_stores_a_non_empty_array(
    mode: str, engines: Engines, tenant: str
) -> None:
    """Invariant 2: unknown is never all, and never a guess either."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src = await make_source(s, tenant)
        doc = await make_document(s, tenant, src)
        await make_chunk(
            s,
            tenant,
            src,
            doc,
            mode=mode,
            jurisdictions=[],
            state="quarantined",
            quarantine_reason="test",
        )
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            src = await make_source(s, tenant)
            doc = await make_document(s, tenant, src)
            await make_chunk(s, tenant, src, doc, mode=mode, jurisdictions=["US-TX"])


@pytest.mark.parametrize(
    ("tenant_is_global", "authority", "rank"),
    [(True, "carrier_to_agency", 50), (False, "carrier_published", 10), (True, "agency_sop", 100)],
)
async def test_authority_must_match_the_scope_it_lives_in(
    tenant_is_global: bool, authority: str, rank: int, engines: Engines, tenant: str
) -> None:
    """Invariants 10 and 19: GLOBAL is carrier_published and nothing else; carrier_published is GLOBAL."""
    tid = GLOBAL if tenant_is_global else tenant
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            src = await make_source(s, tid)
            doc = await make_document(s, tid, src)
            await make_chunk(s, tid, src, doc, authority_type=authority, authority_rank=rank)


async def test_authority_rank_must_match_its_type(engines: Engines, tenant: str) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            src = await make_source(s, tenant)
            doc = await make_document(s, tenant, src)
            await make_chunk(
                s, tenant, src, doc, authority_type="carrier_to_agency", authority_rank=100
            )


async def test_only_one_live_chunk_per_slot(engines: Engines, tenant: str) -> None:
    """Invariant 5: a slot has one live occupant; replacement supersedes, never duplicates."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src = await make_source(s, tenant)
        doc = await make_document(s, tenant, src)
        await make_chunk(s, tenant, src, doc, slot_key="same-slot")
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await make_chunk(s, tenant, src, doc, slot_key="same-slot")


async def test_a_retired_slot_can_be_reoccupied(engines: Engines, tenant: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src = await make_source(s, tenant)
        doc = await make_document(s, tenant, src)
        await make_chunk(s, tenant, src, doc, slot_key="s", state="retired", retired_at=utcnow())
        await make_chunk(s, tenant, src, doc, slot_key="s")


async def test_a_vector_has_one_row_per_embedding_version(engines: Engines, tenant: str) -> None:
    """Two embedding generations of one chunk coexist during re-embedding (docs/02, ADR 0003)."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        _, _, chunk = await make_chain(s, tenant)
        sql = text(
            """
            INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding, tenant_id,
              jurisdictions, jurisdiction_mode, authority_type, authority_rank, corpus_epoch,
              scope_resolution, chunk_state, source_confirmed)
            VALUES (:c, :v, 'model-x', '[0.1,0.2,0.3]'::halfvec, :t, ARRAY['US-TX'], 'explicit_inclusion',
              'carrier_to_agency', 50, 1, 'expanded', 'live', true)
            """
        )
        await s.execute(sql, {"c": chunk, "v": "v1", "t": tenant})
        await s.execute(sql, {"c": chunk, "v": "v2", "t": tenant})
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(sql, {"c": chunk, "v": "v1", "t": tenant})


async def test_a_chunk_cannot_be_deleted_by_an_app_role(engines: Engines, tenant: str) -> None:
    """Invariants 3-5: chunks are superseded or retired by update, never deleted by the app roles."""
    for role in (DbRole.API, DbRole.TENANT, DbRole.GLOBAL):
        for table in ("chunk_ledger", "documents"):
            found = await rows(
                engines,
                f"SELECT has_table_privilege(:r, '{table}', 'DELETE')",
                r=f"aravali_{role.value}",
            )
            assert found[0][0] is False, (role, table)


async def test_grants_keep_app_roles_from_editing_evidence(engines: Engines) -> None:
    """The request path appends evidence; ingest roles supersede, they do not delete ledgers."""
    cases = (
        [
            ("aravali_api", t, "DELETE")
            for t in (
                "query_traces",
                "llm_spend",
                "captured_interactions",
                "feedback_events",
                "ingestion_runs",
            )
        ]
        + [("aravali_api", t, "UPDATE") for t in ("query_traces", "captured_interactions")]
        + [
            (r, t, "DELETE")
            for r in ("aravali_tenant", "aravali_global")
            for t in (
                "sop_rules",
                "appetite_rows",
                "carrier_jurisdiction_status",
                "crawl_attempts",
                "llm_spend",
                "ingestion_runs",
            )
        ]
        + [("aravali_service", "audit_log", "UPDATE"), ("aravali_service", "audit_log", "DELETE")]
    )
    for role, table, priv in cases:
        found = await rows(engines, f"SELECT has_table_privilege(:r, '{table}', '{priv}')", r=role)
        assert found[0][0] is False, (role, table, priv)


async def test_only_workers_may_resolve_a_run_by_id(engines: Engines) -> None:
    for role, allowed in (
        ("aravali_api", False),
        ("aravali_tenant", True),
        ("aravali_global", True),
    ):
        found = await rows(
            engines, "SELECT has_function_privilege(:r, 'fetch_run_scope(uuid)', 'EXECUTE')", r=role
        )
        assert found[0][0] is allowed, role


async def test_a_run_must_say_where_its_bytes_are(engines: Engines, tenant: str) -> None:
    """NOT NULL with no default and no placeholder: a run without an object key cannot be written."""
    for key in (None, "", "   "):
        with pytest.raises(IntegrityError):
            async with plain_session(engines[DbRole.SERVICE]) as s:
                await s.execute(
                    text(
                        "INSERT INTO ingestion_runs (run_id, tenant_id, queue, outcome, trace_id,"
                        " created_at, source_object_key) VALUES (:r, :t, 'tenant-ingest', 'pending',"
                        " :tr, now(), :k)"
                    ),
                    {"r": uuid7(), "t": tenant, "tr": uuid7(), "k": key},
                )
