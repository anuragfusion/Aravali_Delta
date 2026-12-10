"""The reviewer path (ADR 0014): the only way a level-2 chunk goes live or an edge is curated.

Everything runs through the request role (chunks) or the service role (edges), never as owner.
NEVER DELETED.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories import review
from core.db.repositories.review import ConfirmVector
from core.models.context import TenantContext
from core.models.ids import uuid7
from tests.factories import make_chunk, make_document, make_source, make_tenant

pytestmark = pytest.mark.isolation
PENDING = {
    "state": "quarantined",
    "quarantine_reason": "awaiting_human_confirmation",
    "provenance": {"scope_resolution": {"value": "expanded"}},  # enrichment decided the scope
}
CV = ConfirmVector("[0.1,0.2,0.3]", "test-model", "t1", "lexical text")


async def confirm(session: Any, chunk_id: UUID, reviewer: str) -> str:
    """Confirming now needs the chunk's vector (migration 0021), so the tests pass one."""
    return await review.touch_confirm_chunk(session, chunk_id, reviewer, CV)


@pytest_asyncio.fixture
async def w(engines: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        a, b = await make_tenant(s), await make_tenant(s)
        src = await make_source(s, a, "carrier_site")
        doc = await make_document(s, a, src)
        pending = await make_chunk(s, a, src, doc, slot_key="slot-1", **PENDING)
        other_src = await make_source(s, b)
        other = await make_chunk(s, b, other_src, await make_document(s, b, other_src), **PENDING)
    return {
        "a": a,
        "b": b,
        "src": src,
        "doc": doc,
        "pending": pending,
        "other": other,
        "e": engines,
    }


async def run(w: dict[str, Any], tenant: str, fn: Any, *args: Any) -> Any:
    async with tenant_session(w["e"][DbRole.API], TenantContext(tenant)) as s:
        return await fn(s, *args)


async def one(w: dict[str, Any], sql: str, **p: Any) -> Any:
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        return (await s.execute(text(sql), p)).first()


async def test_confirming_makes_the_chunk_live_and_records_who_and_when(w: dict[str, Any]) -> None:
    assert await run(w, w["a"], confirm, w["pending"], "reviewer-1") == "ok"
    r = await one(
        w,
        "SELECT state, confirmed_by, confirmed_at, quarantine_reason, is_confirmed "
        "FROM chunk_ledger WHERE chunk_id = :c",
        c=w["pending"],
    )
    assert (r.state, r.confirmed_by, r.quarantine_reason, r.is_confirmed) == (
        "live",
        "reviewer-1",
        None,
        True,
    )
    assert r.confirmed_at is not None


async def test_confirming_writes_one_audit_row_and_bumps_the_tenant_epoch_once(
    w: dict[str, Any],
) -> None:
    await run(w, w["a"], confirm, w["pending"], "reviewer-1")
    audit = await one(
        w, "SELECT count(*), min(actor), min(action) FROM audit_log WHERE tenant_id = :t", t=w["a"]
    )
    assert tuple(audit) == (1, "reviewer-1", "confirm_chunk")
    assert (
        await one(w, "SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=w["a"])
    ).epoch == 1


async def test_another_tenants_chunk_is_not_found_and_nothing_changes(w: dict[str, Any]) -> None:
    for fn in (confirm, review.touch_reject_chunk):
        assert await run(w, w["b"], fn, w["pending"], "reviewer-9") == "not_found"
    r = await one(
        w, "SELECT state, confirmed_by FROM chunk_ledger WHERE chunk_id = :c", c=w["pending"]
    )
    assert (r.state, r.confirmed_by) == ("quarantined", None)
    assert (await one(w, "SELECT count(*) FROM audit_log WHERE tenant_id = :t", t=w["a"]))[0] == 0


async def test_only_a_chunk_awaiting_confirmation_can_be_confirmed(
    w: dict[str, Any], engines: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        failed = await make_chunk(
            s,
            w["a"],
            w["src"],
            w["doc"],
            state="quarantined",
            quarantine_reason="enrichment_failed",
            authority_type="agency_sop",
            authority_rank=100,
        )
        live = await make_chunk(
            s, w["a"], w["src"], w["doc"], authority_type="agency_sop", authority_rank=100
        )
    for chunk in (failed, live):
        assert await run(w, w["a"], confirm, chunk, "r") == "wrong_state"


async def test_a_chunk_with_no_jurisdiction_mode_cannot_go_live(
    w: dict[str, Any], engines: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        c = await make_chunk(s, w["a"], w["src"], w["doc"], mode=None, **PENDING)
    assert await run(w, w["a"], confirm, c, "r") == "no_mode"
    assert (
        await one(w, "SELECT state FROM chunk_ledger WHERE chunk_id = :c", c=c)
    ).state == "quarantined"


async def test_confirming_twice_is_refused_the_second_time(w: dict[str, Any]) -> None:
    assert await run(w, w["a"], confirm, w["pending"], "r") == "ok"
    assert await run(w, w["a"], confirm, w["pending"], "r") == "wrong_state"
    assert (
        await one(w, "SELECT epoch FROM corpus_epochs WHERE scope_key = :t", t=w["a"])
    ).epoch == 1


async def test_a_blank_reviewer_is_refused(w: dict[str, Any]) -> None:
    assert await run(w, w["a"], confirm, w["pending"], "  ") == "no_reviewer"


async def test_confirming_a_replacement_retires_its_live_predecessor_in_the_same_step(
    w: dict[str, Any], engines: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        lin = uuid4()  # a replacement carries its predecessor's lineage
        old = await make_chunk(s, w["a"], w["src"], w["doc"], slot_key="slot-9", lineage_id=lin)
        new = await make_chunk(
            s, w["a"], w["src"], w["doc"], slot_key="slot-9", lineage_id=lin, **PENDING
        )
    assert await run(w, w["a"], confirm, new, "r") == "ok"
    rows = {
        r.chunk_id: r
        for r in (
            await _rows(
                w,
                "SELECT chunk_id, state, superseded_by FROM chunk_ledger WHERE slot_key = 'slot-9' AND source_id = :s",
                s=w["src"],
            )
        )
    }
    assert (
        rows[old].state == "retired"
        and rows[old].superseded_by == new
        and rows[new].state == "live"
    )


async def _rows(w: dict[str, Any], sql: str, **p: Any) -> list[Any]:
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), p)).all())


async def test_rejecting_retires_it_and_never_makes_it_live(w: dict[str, Any]) -> None:
    assert await run(w, w["a"], review.touch_reject_chunk, w["pending"], "r") == "ok"
    r = await one(
        w,
        "SELECT state, confirmed_by, retired_at FROM chunk_ledger WHERE chunk_id = :c",
        c=w["pending"],
    )
    assert (r.state, r.confirmed_by) == ("retired", None) and r.retired_at is not None
    assert await run(w, w["a"], confirm, w["pending"], "r") == "wrong_state"


async def test_rejecting_clears_the_stale_flag_it_caused(w: dict[str, Any], engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        lin = uuid4()
        old = await make_chunk(s, w["a"], w["src"], w["doc"], slot_key="slot-7", lineage_id=lin)
        await s.execute(
            text("UPDATE chunk_ledger SET is_stale = true WHERE chunk_id = :c"), {"c": old}
        )
        new = await make_chunk(
            s, w["a"], w["src"], w["doc"], slot_key="slot-7", lineage_id=lin, **PENDING
        )
    await run(w, w["a"], review.touch_reject_chunk, new, "r")
    assert (
        await one(w, "SELECT is_stale FROM chunk_ledger WHERE chunk_id = :c", c=old)
    ).is_stale is False


async def test_the_queue_lists_only_the_callers_pending_chunks(w: dict[str, Any]) -> None:
    mine = await run(w, w["a"], review.fetch_review_queue)
    assert [i.chunk_id for i in mine] == [w["pending"]]
    assert [i.chunk_id for i in await run(w, w["b"], review.fetch_review_queue)] == [w["other"]]


async def test_the_request_role_still_cannot_set_confirmation_directly(w: dict[str, Any]) -> None:
    """Only the function can: the table-level path stays closed (ADR 0012)."""
    with pytest.raises(DBAPIError):
        await run(w, w["a"], _direct)


async def _direct(s: Any) -> None:
    await s.execute(
        text("UPDATE chunk_ledger SET confirmed_by = 'me', confirmed_at = now(), state = 'live'")
    )


async def test_a_function_called_without_a_tenant_context_fails_closed(w: dict[str, Any]) -> None:
    with pytest.raises(DBAPIError):
        async with plain_session(w["e"][DbRole.API]) as s:
            await confirm(s, w["pending"], "r")


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
async def test_ingest_roles_cannot_call_the_chunk_review_functions(
    role: DbRole, w: dict[str, Any]
) -> None:
    with pytest.raises(DBAPIError):
        async with tenant_session(w["e"][role], TenantContext(w["a"])) as s:
            await confirm(s, w["pending"], "r")


# ---- ontology edges (staff only, through the service role) -----------------------------------


async def _edge(w: dict[str, Any]) -> UUID:
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        a, b, e = uuid7(), uuid7(), uuid4()
        await s.execute(
            text(
                "INSERT INTO concepts (concept_id, canonical_name, kind) VALUES (:a,'a','class'), (:b,'b','class')"
            ),
            {"a": a, "b": b},
        )
        await s.execute(
            text(
                "INSERT INTO concept_edges (edge_id, from_id, to_id, relation, confidence, source) VALUES (:e,:a,:b,'excludes',0.9,'t')"
            ),
            {"e": e, "a": a, "b": b},
        )
    return e


async def edge_call(w: dict[str, Any], fn: Any, edge: UUID, who: str = "staff-1") -> str:
    async with plain_session(w["e"][DbRole.SERVICE]) as s:
        return await fn(s, edge, who)  # type: ignore[no-any-return]


async def test_a_staff_member_can_curate_a_proposed_edge(w: dict[str, Any]) -> None:
    e = await _edge(w)
    assert await edge_call(w, review.touch_curate_edge, e) == "ok"
    r = await one(w, "SELECT status, reviewed_by FROM concept_edges WHERE edge_id = :e", e=e)
    assert (r.status, r.reviewed_by) == ("curated", "staff-1")
    assert (
        await one(
            w,
            "SELECT count(*) FROM audit_log WHERE action = 'curate_edge' AND detail->>'edge_id' = :e",
            e=str(e),
        )
    )[0] == 1


async def test_a_rejected_edge_cannot_later_be_curated(w: dict[str, Any]) -> None:
    e = await _edge(w)
    assert await edge_call(w, review.touch_reject_edge, e) == "ok"
    assert await edge_call(w, review.touch_curate_edge, e) == "wrong_state"


async def test_curating_an_unknown_edge_or_without_a_name_is_refused(w: dict[str, Any]) -> None:
    assert await edge_call(w, review.touch_curate_edge, uuid4()) == "not_found"
    assert await edge_call(w, review.touch_curate_edge, await _edge(w), " ") == "no_reviewer"


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT, DbRole.GLOBAL])
async def test_no_application_role_can_call_the_edge_review_functions(
    role: DbRole, w: dict[str, Any]
) -> None:
    e = await _edge(w)
    with pytest.raises(DBAPIError):
        async with plain_session(w["e"][role]) as s:
            await review.touch_curate_edge(s, e, "x")
