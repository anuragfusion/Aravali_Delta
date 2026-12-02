"""Findings 4 and invariant 8: non-live facts are invisible to requests; edges need a reviewer."""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.models.context import TenantContext
from core.models.ids import uuid7
from tests.factories import make_carrier, make_chunk, make_document, make_source, make_tenant

pytestmark = pytest.mark.isolation


@pytest_asyncio.fixture
async def w(engines: Any) -> dict[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
        src = await make_source(s, t)
        doc = await make_document(s, t, src)
        carrier = await make_carrier(s)
        lob = f"lob-{uuid7().hex[-10:]}"
        await s.execute(
            text("INSERT INTO lines_of_business (lob_code, name) VALUES (:l, 'x')"), {"l": lob}
        )
        quarantined = await make_chunk(
            s, t, src, doc, state="quarantined", quarantine_reason="awaiting_human_confirmation"
        )
        confirmed = await make_chunk(s, t, src, doc)
        for chunk, state, conf in ((quarantined, "quarantined", False), (confirmed, "live", True)):
            await s.execute(
                text(
                    "INSERT INTO carrier_jurisdiction_status (status_id, tenant_id, carrier_id, "
                    "jurisdiction_code, lob_code, status, source_chunk_id, authority_type, "
                    "authority_rank, state, source_confirmed) VALUES (:i, :t, :c, 'US-TX', :l, "
                    "'active', :ch, 'carrier_to_agency', 50, :st, :cf)"
                ),
                {
                    "i": uuid7(),
                    "t": t,
                    "c": carrier,
                    "l": lob,
                    "ch": chunk,
                    "st": state,
                    "cf": conf,
                },
            )
    return {"t": t, "engines": engines}


async def states_seen_by(w: dict[str, Any], role: DbRole) -> set[str]:
    async with tenant_session(w["engines"][role], TenantContext(w["t"])) as s:
        rows = await s.execute(text("SELECT state FROM carrier_jurisdiction_status"))
        return {r[0] for r in rows}


async def test_the_request_path_never_sees_a_quarantined_fact(w: dict[str, Any]) -> None:
    assert await states_seen_by(w, DbRole.API) == {"live"}


async def test_the_tenant_worker_still_sees_its_quarantined_facts_to_review_them(
    w: dict[str, Any],
) -> None:
    assert await states_seen_by(w, DbRole.TENANT) == {"live", "quarantined"}


async def test_the_request_path_cannot_write_facts(w: dict[str, Any]) -> None:
    with pytest.raises(DBAPIError):
        async with tenant_session(w["engines"][DbRole.API], TenantContext(w["t"])) as s:
            await s.execute(text("UPDATE carrier_jurisdiction_status SET state = 'live'"))


async def _edge(engines: Any, status: str, *, reviewer: bool) -> None:
    cols, vals = "status", ":st"
    if reviewer:
        cols += ", reviewed_by, reviewed_at"
        vals += ", 'reviewer-1', now()"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        a, b = uuid7(), uuid7()
        concepts = "INSERT INTO concepts (concept_id, canonical_name, kind) VALUES (:a,'a','class'), (:b,'b','class')"
        await s.execute(text(concepts), {"a": a, "b": b})
        edge = (
            f"INSERT INTO concept_edges (edge_id, from_id, to_id, relation, confidence, source, {cols}) "
            f"VALUES (:e, :a, :b, 'excludes', 0.9, 'test', {vals})"
        )
        await s.execute(text(edge), {"e": uuid7(), "a": a, "b": b, "st": status})


async def test_an_edge_is_born_proposed(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        a, b, e = uuid7(), uuid7(), uuid7()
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
        assert (
            await s.scalar(text("SELECT status FROM concept_edges WHERE edge_id = :e"), {"e": e})
            == "proposed"
        )


async def test_curated_without_a_reviewer_is_refused(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        await _edge(engines, "curated", reviewer=False)


async def test_curated_with_a_reviewer_is_allowed_for_the_review_path(engines: Any) -> None:
    await _edge(engines, "curated", reviewer=True)


@pytest.mark.parametrize("column", ["status", "reviewed_by", "reviewed_at"])
async def test_the_ontology_writer_can_neither_insert_nor_set_review_columns(
    column: str, engines: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for priv in ("INSERT", "UPDATE"):
            ok = await s.scalar(
                text("SELECT has_column_privilege('aravali_global', 'concept_edges', :c, :p)"),
                {"c": column, "p": priv},
            )
            assert ok is False, (column, priv)
