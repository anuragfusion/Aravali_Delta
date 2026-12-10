"""A level-2 replacement is tied to its predecessor by LINEAGE, never by slot (owner, 2026-12-10).

A slot is a position and a lineage is an identity. A slot move (ADR 0049) puts an unrelated, unchanged
chunk on the slot a quarantined replacement was written for, and parks the real predecessor. Confirm,
reject and the review queue used to ask "who sits at this slot": the answer was the wrong chunk, which
retired a sound fact and deleted its vector without an error. Synthetic text only."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories.review import fetch_review_queue
from core.models.context import TenantContext
from tests.factories import make_carrier, make_chunk, make_document, make_source, make_tenant
from tests.integration.test_vector_writer_sql import PROV, confirm, vector, write

pytestmark = pytest.mark.integration
PENDING = {"state": "quarantined", "quarantine_reason": "awaiting_human_confirmation"}


async def moved_world(
    engines: Any, with_m: bool = True
) -> tuple[str, UUID, UUID, UUID | None, UUID]:
    """P (live, stale, parked off the slot), M (live, unrelated, now ON the slot), Q (the pending
    replacement of P, written for the slot). Returns tenant, source, P, M, Q."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source = await make_source(s, tenant, "email", await make_carrier(s))
        doc = await make_document(s, tenant, source)
        lineage = uuid4()
        kw: dict[str, Any] = {"provenance": PROV}
        p = await make_chunk(s, tenant, source, doc, lineage_id=lineage,
                             slot_key="slot-1#parked:x", **kw)  # fmt: skip
        m = await make_chunk(s, tenant, source, doc, slot_key="slot-1", **kw) if with_m else None
        q = await make_chunk(s, tenant, source, doc, lineage_id=lineage, slot_key="slot-1",
                             **PENDING, **kw)  # fmt: skip
        await s.execute(text("UPDATE chunk_ledger SET revision = 2 WHERE chunk_id = :q"), {"q": q})
        await s.execute(
            text("UPDATE chunk_ledger SET is_stale = true WHERE chunk_id = :p"), {"p": p}
        )
    await write(engines, tenant, p)
    if m is not None:
        await write(engines, tenant, m)
    return tenant, source, p, m, q


async def retire(engines: Any, chunk: UUID) -> None:
    """What a crawl does: the vector goes first (the index never outlives `live`), then the row."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(text("DELETE FROM vector_store WHERE chunk_id = :c"), {"c": chunk})
        await s.execute(
            text(
                "UPDATE chunk_ledger SET state = 'retired', retired_at = now() WHERE chunk_id = :c"
            ),
            {"c": chunk},
        )


async def states(engines: Any, *ids: UUID) -> dict[UUID, tuple[str, bool]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        rows = await s.execute(
            text("SELECT chunk_id, state, is_stale FROM chunk_ledger WHERE chunk_id = ANY(:i)"),
            {"i": list(ids)},
        )
        return {r[0]: (r[1], r[2]) for r in rows}


async def test_confirm_refuses_when_an_unrelated_chunk_sits_on_the_slot_and_changes_nothing(
    engines: Any,
) -> None:
    """Before: confirm retired whoever sat at the slot (M, an unrelated sound fact) and deleted its
    vector, silently. Now it matches the predecessor by lineage, and a slot held by another lineage is
    a refusal (`slot_taken`) with nothing written."""
    tenant, _, p, m, q = await moved_world(engines)
    assert await confirm(engines, tenant, q) == "slot_taken"
    got = await states(engines, p, m, q)
    assert (got[p][0], got[m][0], got[q][0]) == ("live", "live", "quarantined")
    assert len(await vector(engines, m)) == 1 and len(await vector(engines, p)) == 1


async def test_confirming_retires_the_predecessor_by_lineage_even_when_it_was_parked(
    engines: Any,
) -> None:
    tenant, _, p, _, q = await moved_world(engines, with_m=False)
    assert await confirm(engines, tenant, q) == "ok"
    got = await states(engines, p, q)
    assert (got[p][0], got[q][0]) == ("retired", "live") and await vector(engines, p) == []


async def test_a_confirmed_replacement_names_its_predecessor_in_the_audit_entry(
    engines: Any,
) -> None:
    tenant, _, p, _, q = await moved_world(engines, with_m=False)
    await confirm(engines, tenant, q)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        detail = await s.scalar(
            text("SELECT detail FROM audit_log WHERE tenant_id = :t AND action = 'confirm_chunk'"),
            {"t": tenant},
        )
    assert detail["retired"] == [str(p)] and detail["predecessor_missing"] is False


async def test_confirming_a_replacement_whose_predecessor_is_gone_retires_nothing_and_says_so(
    engines: Any,
) -> None:
    """Revision 2 means a predecessor existed. None live on the lineage is an anomaly: the confirm
    does not reach for whoever sits at the slot, and it leaves its own countable audit entry."""
    tenant, _, p, _, q = await moved_world(engines, with_m=False)
    await retire(engines, p)
    assert await confirm(engines, tenant, q) == "ok"
    assert (await states(engines, q))[q][0] == "live"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(
            text("SELECT count(*) FROM audit_log WHERE tenant_id = :t "
                 "AND action = 'confirm_chunk_predecessor_missing'"),
            {"t": tenant},
        )  # fmt: skip
    assert n == 1


async def test_confirming_a_first_version_expects_no_predecessor_and_raises_no_anomaly(
    engines: Any,
) -> None:
    tenant, _, _, _, q = await moved_world(engines, with_m=False)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(text("UPDATE chunk_ledger SET revision = 1, lineage_id = :l WHERE chunk_id = :q"),
                        {"l": uuid4(), "q": q})  # fmt: skip
    assert await confirm(engines, tenant, q) == "ok"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(
            text("SELECT count(*) FROM audit_log WHERE tenant_id = :t "
                 "AND action = 'confirm_chunk_predecessor_missing'"),
            {"t": tenant},
        )  # fmt: skip
    assert n == 0


async def test_rejecting_a_replacement_clears_the_staleness_of_its_own_predecessor(
    engines: Any,
) -> None:
    tenant, _, p, m, q = await moved_world(engines)
    async with tenant_session(engines[DbRole.API], TenantContext(tenant)) as s:
        assert (
            await s.scalar(text("SELECT review_reject_chunk(:c, 'reviewer-a')"), {"c": q}) == "ok"
        )
    got = await states(engines, p, m)
    assert got[p] == ("live", False) and got[m] == ("live", False)


async def test_the_review_queue_says_would_supersede_by_lineage_not_by_slot(engines: Any) -> None:
    """True when the replacement has a live predecessor wherever it sits; False when only an unrelated
    chunk occupies the slot."""
    tenant, _, p, _, q = await moved_world(engines)
    async with tenant_session(engines[DbRole.API], TenantContext(tenant)) as s:
        assert [i.would_supersede for i in await fetch_review_queue(s)] == [True]
    await retire(engines, p)
    async with tenant_session(engines[DbRole.API], TenantContext(tenant)) as s:
        assert [i.would_supersede for i in await fetch_review_queue(s)] == [False]
