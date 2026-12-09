"""Two flags and one count (owner ruling 2026-12-09, ADR 0048): a GLOBAL source with a live document and
no live rows is `no_rows` (the first-day case: nothing to compare with, so a delta alarm never fires);
a new document whose rows fell under the ratio is `rows_dropped`; sources declared prose are counted,
because every escape hatch is counted. Fictitious ids."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.appetite import insert_appetite_rows
from core.db.repositories.ops import fetch_ops_rows, fetch_prose_declared_count
from tests.factories import GLOBAL, make_carrier, make_chain, make_document
from tests.integration.test_appetite_rows_write import _lobs, _new

pytestmark = pytest.mark.integration
RATIO = 0.5
DECLARE = "expected_shape = 'prose', expected_shape_note = 'read p1-3: a list of sentences, no table', expected_shape_by = 'anurag', expected_shape_at = now()"  # noqa: E501


async def sql(session: Any, q: str, **p: Any) -> None:
    await session.execute(text(q), p)


async def source_with_doc(s: Any, with_rows: bool = False) -> UUID:
    source, _, chunk_id = await make_chain(s, GLOBAL)
    if with_rows:
        carrier = await make_carrier(s)
        await insert_appetite_rows(s, _new(chunk_id, source, "live"), carrier)
    return source


async def health_of(s: Any, source: UUID) -> str:
    rows = await fetch_ops_rows(s, None, 1000, 0, RATIO)
    (row,) = [r for r in rows if r["source_id"] == source]
    return str(row["health"])


async def test_a_global_source_with_a_live_document_and_no_rows_is_no_rows(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await health_of(s, await source_with_doc(s)) == "no_rows"


async def test_a_source_with_rows_is_not_no_rows(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await health_of(s, await source_with_doc(s, with_rows=True)) == "ok"


async def test_a_source_a_person_declared_prose_with_no_rows_is_not_flagged(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await source_with_doc(s)
        await sql(s, f"UPDATE sources_registry SET {DECLARE} WHERE source_id = :s", s=source)
        assert await health_of(s, source) == "ok"


async def test_no_rows_can_be_asked_for_by_name(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await source_with_doc(s)
        names = {r["source_id"] for r in await fetch_ops_rows(s, "no_rows", 1000, 0, RATIO)}
        assert source in names


async def test_a_tenant_source_is_never_no_rows(engines: Any) -> None:
    """An agency SOP is not an appetite guide: only GLOBAL carrier content is expected to yield rows."""
    from tests.factories import make_tenant

    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source, _, _ = await make_chain(s, tenant)
        assert await health_of(s, source) == "ok"


async def two_documents(s: Any, prev: int | None, now: int | None) -> UUID:
    """A source whose first document (prev rows) was superseded by a second (now rows), and whose live
    chunk carries one live row."""
    source, doc1, chunk_id = await make_chain(s, GLOBAL)
    doc2 = await make_document(s, GLOBAL, source)
    await sql(s, "UPDATE documents SET row_count = :n, superseded_by = :d2 WHERE document_id = :d1",
              n=prev, d1=doc1, d2=doc2)  # fmt: skip
    await sql(s, "UPDATE documents SET row_count = :n WHERE document_id = :d", n=now, d=doc2)
    await insert_appetite_rows(s, _new(chunk_id, source, "live"), await make_carrier(s))
    return source


async def test_a_new_document_with_rows_fallen_under_the_ratio_is_rows_dropped(
    engines: Any,
) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await two_documents(s, prev=100, now=10)
        assert await health_of(s, source) == "rows_dropped"


async def test_rows_at_the_ratio_or_a_document_with_no_recorded_count_is_not_rows_dropped(
    engines: Any,
) -> None:
    """NULL is never read as zero (invariant 17): a document ingested before the count existed has none."""
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        at_ratio = await two_documents(s, prev=100, now=50)
        unknown_before = await two_documents(s, prev=None, now=3)
        for source in (at_ratio, unknown_before):
            assert await health_of(s, source) == "ok"


async def test_the_prose_declared_sources_are_counted(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        before = await fetch_prose_declared_count(s)
        source = await source_with_doc(s)
        await sql(s, f"UPDATE sources_registry SET {DECLARE} WHERE source_id = :s", s=source)
        assert await fetch_prose_declared_count(s) == before + 1


# ---- the declaration is a record, not a flag: who looked, what they saw, when ------------------------


async def declare(engines: Any, set_clause: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await source_with_doc(s)
        await sql(s, f"UPDATE sources_registry SET {set_clause} WHERE source_id = :s", s=source)


@pytest.mark.parametrize("shape", ["class_list", "matrix", "none", "table"])
async def test_only_prose_can_be_declared(engines: Any, shape: str) -> None:
    """Every other shape is detected, never declared: a declaration would hide a detection failure."""
    with pytest.raises(IntegrityError):
        await declare(engines, DECLARE.replace("'prose'", f"'{shape}'"))


@pytest.mark.parametrize("missing", ["note", "by", "at"])
async def test_a_declaration_needs_who_what_and_when(engines: Any, missing: str) -> None:
    parts = {
        "note": "expected_shape_note = ''", "by": "expected_shape_by = ''",
        "at": "expected_shape_at = NULL",
    }  # fmt: skip
    clause = ", ".join(parts[k] if k == missing else v for k, v in {
        "note": "expected_shape_note = 'read p1: sentences'", "by": "expected_shape_by = 'anurag'",
        "at": "expected_shape_at = now()"}.items())  # fmt: skip
    with pytest.raises(IntegrityError):
        await declare(engines, f"expected_shape = 'prose', {clause}")


async def test_an_undeclared_source_carries_no_declaration_text(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        await declare(engines, "expected_shape_note = 'stray note'")
