"""A vector exists only for a live (and, for level 2, confirmed) chunk (0016). NEVER DELETED."""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.factories import make_chunk, make_document, make_source, make_tenant
from tests.vectors import DECIDED, EMB, vectors_for

pytestmark = pytest.mark.isolation

VECTOR = """
INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding, tenant_id,
  jurisdictions, jurisdiction_mode, authority_type, authority_rank, corpus_epoch,
  scope_resolution, chunk_state, source_confirmed)
VALUES (:c, 'v1', 'model-x', '[0.1,0.2,0.3]'::halfvec, :t, ARRAY['US-TX'], 'explicit_inclusion',
  :auth, :rank, 1, 'expanded', :state, :conf)
"""


@pytest_asyncio.fixture
async def w(engines: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
        src = await make_source(s, t)
        doc = await make_document(s, t, src)
        out: dict[str, Any] = {"t": t, "engines": engines}
        out["live"] = await make_chunk(
            s, t, src, doc, authority_type="agency_sop", authority_rank=100
        )
        out["live_l2"] = await make_chunk(s, t, src, doc)  # factory confirms live level-2
        out["quarantined"] = await make_chunk(
            s, t, src, doc, state="quarantined", quarantine_reason="awaiting_human_confirmation"
        )
    return out


async def vec(w: dict[str, Any], chunk: UUID, **over: Any) -> None:
    row = {
        "c": chunk,
        "t": w["t"],
        "auth": "carrier_to_agency",
        "rank": 50,
        "state": "live",
        "conf": True,
    }
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        await s.execute(text(VECTOR), row | over)


async def test_a_live_chunk_can_be_indexed(w: dict[str, Any]) -> None:
    await vec(w, w["live"], auth="agency_sop", rank=100, conf=False)
    await vec(w, w["live_l2"])


async def test_a_quarantined_chunk_cannot_be_indexed_however_the_row_is_labelled(
    w: dict[str, Any],
) -> None:
    with pytest.raises(IntegrityError):
        await vec(w, w["quarantined"], state="quarantined", conf=False)  # honest label: CHECK
    with pytest.raises(IntegrityError):
        await vec(w, w["quarantined"], state="live", conf=True)  # a lie: the foreign key
    with pytest.raises(IntegrityError):
        await vec(w, w["quarantined"], state="live", conf=False)


async def test_an_unconfirmed_level2_vector_is_refused(w: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        await vec(w, w["live_l2"], conf=False)


async def test_a_chunk_cannot_leave_live_while_it_is_indexed(w: dict[str, Any]) -> None:
    """Loud, not silent: a retired chunk must never stay searchable."""
    await vec(w, w["live"], auth="agency_sop", rank=100, conf=False)
    with pytest.raises(IntegrityError):
        async with plain_session(w["engines"][DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "UPDATE chunk_ledger SET state = 'retired', retired_at = now() WHERE chunk_id = :c"
                ),
                {"c": w["live"]},
            )


async def _indexed_chunk_in_a_crawled_source(w: dict[str, Any]) -> tuple[UUID, UUID, UUID]:
    from core.db.repositories.runs import insert_run
    from core.models.runs import Queue

    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        src = await make_source(s, w["t"], "carrier_site")
        doc = await make_document(s, w["t"], src)
        old = await make_chunk(
            s, w["t"], src, doc, slot_key="slot-1", authority_type="agency_sop", authority_rank=100
        )
        run = uuid4()
        await insert_run(
            s,
            run_id=run,
            tenant_id=w["t"],
            queue=Queue.TENANT,
            trace_id=uuid4(),
            source_object_key=f"runs/{run}",
        )
        row = {
            "c": old,
            "t": w["t"],
            "auth": "agency_sop",
            "rank": 100,
            "state": "live",
            "conf": False,
        }
        await s.execute(text(VECTOR), row)
    return src, old, run


async def test_retiring_through_the_engine_removes_the_vector_first(
    w: dict[str, Any], settings: Settings
) -> None:
    from datetime import UTC, datetime

    from core.db import tenant_session
    from core.hashing.apply import ingest
    from core.hashing.hashes import chunk_hash
    from core.models.context import TenantContext
    from core.models.ingest import IncomingChunk, IngestRequest

    src, old, run = await _indexed_chunk_in_a_crawled_source(w)
    new = IncomingChunk(
        chunk_hash("edited", "P"),
        "slot-1",
        "P",
        "P",
        0,
        "edited",
        1,
        "prose",
        "agency_sop",
        "unknown",
        provenance=DECIDED,
    )
    req = IngestRequest(
        run,
        src,
        "r2",
        "c2",
        (new,),
        "p1",
        "n1",
        datetime(2026, 1, 1, tzinfo=UTC),
        vectors=vectors_for([new]),
        embedding=EMB,
    )
    async with tenant_session(w["engines"][DbRole.TENANT], TenantContext(w["t"])) as s:
        res = await ingest(s, req, settings)
    assert (res.outcome, res.retired) == ("ok", 1)
    async with plain_session(w["engines"][DbRole.SERVICE]) as s:
        q = "SELECT count(*) FROM vector_store WHERE chunk_id = :c"
        assert await s.scalar(text(q), {"c": old}) == 0
        q = "SELECT state FROM chunk_ledger WHERE chunk_id = :c"
        assert await s.scalar(text(q), {"c": old}) == "retired"
