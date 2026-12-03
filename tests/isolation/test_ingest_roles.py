"""What the ingest roles can and cannot do to the ledger (invariants 1, 3, 4, 5). NEVER DELETED."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories.runs import insert_run
from core.hashing.apply import ingest
from core.models.context import TenantContext
from core.models.ingest import IncomingChunk, IngestRequest
from core.models.runs import Queue
from tests.factories import GLOBAL, make_carrier, make_chain, make_source, make_tenant
from tests.integration.test_ingest_delta import T0
from tests.vectors import DECIDED, with_vectors

pytestmark = pytest.mark.isolation


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
@pytest.mark.parametrize(
    "column", ["text", "chunk_hash", "stable_path", "jurisdictions", "authority_rank"]
)
async def test_ingest_roles_cannot_overwrite_a_chunk_in_place(
    role: DbRole, column: str, engines: Any
) -> None:
    """Invariant 5: supersede, never overwrite. Only bookkeeping columns are updatable."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        await make_chain(s, tenant)
    value = {
        "text": "'x'",
        "chunk_hash": "'x'",
        "stable_path": "'x'",
        "jurisdictions": "ARRAY['US-TX']",
        "authority_rank": "100",
    }[column]
    with pytest.raises(DBAPIError):
        async with tenant_session(engines[role], TenantContext(tenant)) as s:
            await s.execute(text(f"UPDATE chunk_ledger SET {column} = {value}"))


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
async def test_ingest_roles_still_hold_the_bookkeeping_updates(role: DbRole, engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for col in ("last_seen_at", "pending_retire_count", "is_stale", "state", "superseded_by"):
            ok = await s.scalar(
                text("SELECT has_column_privilege(:r, 'chunk_ledger', :c, 'UPDATE')"),
                {"r": f"aravali_{role.value}", "c": col},
            )
            assert ok is True, col


async def test_a_tenant_ingest_cannot_write_a_global_chunk(
    engines: Any, settings: Settings
) -> None:
    """Invariant 1, through the real engine: a source row for GLOBAL is invisible to a tenant run."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        carrier = await make_carrier(s)
        global_source = await make_source(s, GLOBAL, "carrier_site", carrier)
        run_id = uuid4()
        await insert_run(
            s,
            run_id=run_id,
            tenant_id=tenant,
            queue=Queue.TENANT,
            trace_id=uuid4(),
            source_object_key=f"runs/{run_id}",
        )
    chunk = IncomingChunk(
        "h",
        "slot",
        "p",
        "p",
        0,
        "t",
        1,
        "prose",
        "carrier_published",
        "unknown",
        provenance=DECIDED,
    )
    req = IngestRequest(
        run_id, global_source, "r", "c", (chunk,), "p1", "n1", T0, **with_vectors(chunk)
    )
    with pytest.raises(LookupError):  # RLS hides the GLOBAL source from the tenant role
        async with tenant_session(engines[DbRole.TENANT], TenantContext(tenant)) as s:
            await ingest(s, req, settings)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert (
            await s.scalar(
                text("SELECT count(*) FROM chunk_ledger WHERE source_id = :s"), {"s": global_source}
            )
            == 0
        )


async def test_global_ingest_writes_global_chunks_and_bumps_the_carriers_epoch(
    engines: Any, settings: Settings
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source = await make_source(s, GLOBAL, "carrier_site", carrier)
        run_id = uuid4()
        await insert_run(
            s,
            run_id=run_id,
            tenant_id=GLOBAL,
            queue=Queue.GLOBAL,
            trace_id=uuid4(),
            source_object_key=f"runs/{run_id}",
        )
    chunk = IncomingChunk(
        "h1",
        "slot",
        "p",
        "p",
        0,
        "t",
        1,
        "prose",
        "carrier_published",
        "unknown",
        provenance=DECIDED,
    )
    req = IngestRequest(run_id, source, "r", "c", (chunk,), "p1", "n1", T0, **with_vectors(chunk))
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        res = await ingest(s, req, settings)
    assert res.inserted == 1
    async with plain_session(engines[DbRole.SERVICE]) as s:
        state = await s.scalar(
            text("SELECT state FROM chunk_ledger WHERE source_id = :s"), {"s": source}
        )
        epoch = await s.scalar(
            text("SELECT epoch FROM corpus_epochs WHERE scope_key = :k"), {"k": f"GLOBAL:{carrier}"}
        )
    assert (state, epoch) == ("live", 1)
