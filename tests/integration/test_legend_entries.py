"""document_legend_entries (ADR 0050): a level exists only once a named human confirmed it.

Synthetic text only. The level is NULL (unknown) until `confirm_legend_entry` runs, once.
"""

from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from tests.factories import GLOBAL, make_document, make_source

pytestmark = pytest.mark.integration
ALLOWED = ("anurag",)
SIX = ("target", "acceptable", "restricted", "declined", "not_applicable", "unknown")
INSERT = (
    "INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, kind, mark, "
    "wording, evidence) VALUES (gen_random_uuid(), :d, 'GLOBAL', 1, :k, :m, 'status-1', 'ev')"
)


def cand(mark: str | None = "*", kind: str = "legend") -> LegendCandidate:
    return LegendCandidate(1, kind, mark, False, "status-1", "Legend: * = status-1")


@pytest_asyncio.fixture
async def doc(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_document(s, GLOBAL, await make_source(s, GLOBAL))


async def stored(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        return await legend.fetch_legend_entries(s, doc)


async def confirm(engines: Any, entry: UUID, level: str, who: str) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.touch_confirm_legend_entry(s, entry, level, who, ALLOWED)


async def one_entry(engines: Any, doc: UUID) -> UUID:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand()]) == 1
    return (await stored(engines, doc))[0].entry_id


@pytest.mark.parametrize("who", ["", "   ", "someone-else"])
async def test_a_legend_level_without_a_named_confirmer_is_refused(
    engines: Any, doc: UUID, who: str
) -> None:
    entry = await one_entry(engines, doc)
    assert await confirm(engines, entry, "target", who) == "not_allowed"
    assert (await stored(engines, doc))[0].level is None


@pytest.mark.parametrize("by", [None, "", "  "])
async def test_a_level_with_a_blank_confirmer_is_refused_by_the_check(
    engines: Any, doc: UUID, by: str | None
) -> None:
    """Direct SQL as the owner (grants are not in the way): the CHECKs say no."""
    sql = INSERT.replace("evidence)", "evidence, level, confirmed_by, confirmed_at)")
    sql = sql.replace("'ev')", "'ev', 'target', :by, now())")
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(text(sql), {"d": doc, "k": "legend", "m": "*", "by": by})


async def test_a_legend_level_outside_the_six_is_refused(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    with pytest.raises(ValueError):
        await confirm(engines, entry, "preferred", "anurag")
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(
                text(
                    "INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, "
                    "kind, mark, wording, evidence, level, confirmed_by, confirmed_at) VALUES "
                    "(gen_random_uuid(), :d, 'GLOBAL', 2, 'legend', '+', 'w', 'e', 'preferred', "
                    "'anurag', now())"
                ),
                {"d": doc},
            )
    assert [e.level for e in await stored(engines, doc)] == [None]


async def test_a_duplicate_entry_with_a_null_mark_is_refused(engines: Any, doc: UUID) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand(None, "heading")]) == 1
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand(None, "heading")]) == 0
    with pytest.raises(IntegrityError):  # the raw INSERT proves NULLS NOT DISTINCT, not the repo
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(text(INSERT), {"d": doc, "k": "heading", "m": None})
    assert len(await stored(engines, doc)) == 1


async def test_confirm_sets_level_and_confirmer_together(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    assert await confirm(engines, entry, "restricted", "anurag") == "confirmed"
    (e,) = await stored(engines, doc)
    assert (e.level, e.confirmed_by) == ("restricted", "anurag")
    assert e.confirmed_at is not None
    assert await confirm(engines, UUID(int=1), "target", "anurag") == "unknown_entry"


async def test_a_confirmed_entry_cannot_be_confirmed_again(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    assert await confirm(engines, entry, "restricted", "anurag") == "confirmed"
    assert await confirm(engines, entry, "target", "anurag") == "already_confirmed"
    assert (await stored(engines, doc))[0].level == "restricted"


async def test_an_unconfirmed_entry_reads_as_level_none_never_as_a_level(
    engines: Any, doc: UUID
) -> None:
    await one_entry(engines, doc)
    (e,) = await stored(engines, doc)
    assert e.level is None and e.confirmed_by is None and e.confirmed_at is None
    assert e.level not in SIX


async def test_the_function_is_not_executable_by_the_ingest_role(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    with pytest.raises(DBAPIError):
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await s.execute(
                text("SELECT confirm_legend_entry(:e, 'target', 'anurag')"), {"e": entry}
            )


async def test_a_wording_over_the_limit_is_refused_loudly(engines: Any, doc: UUID) -> None:
    long = LegendCandidate(1, "legend", "*", False, "w" * 1001, "ev")
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await legend.insert_legend_entries(s, doc, [long])
    assert await stored(engines, doc) == []


async def test_a_legend_entry_cannot_be_written_for_an_agency_tenant(
    engines: Any, doc: UUID
) -> None:
    with pytest.raises(IntegrityError, match="tenant_id"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(INSERT.replace("'GLOBAL'", "'agy_x'")), {"d": doc, "k": "legend", "m": "*"}
            )


async def test_the_function_refuses_a_level_outside_the_six(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    with pytest.raises(DBAPIError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text("SELECT confirm_legend_entry(:e, 'preferred', 'anurag')"), {"e": entry}
            )
    assert (await stored(engines, doc))[0].level is None


@pytest.mark.parametrize("who", [" anurag", "", "anurag "])
async def test_the_function_returns_no_reviewer_for_a_padded_or_empty_name(
    engines: Any, doc: UUID, who: str
) -> None:
    entry = await one_entry(engines, doc)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        q = text("SELECT confirm_legend_entry(:e, 'target', :w)")
        assert await s.scalar(q, {"e": entry, "w": who}) == "no_reviewer"
    assert (await stored(engines, doc))[0].level is None


async def test_the_owner_cannot_update_an_already_confirmed_row(engines: Any, doc: UUID) -> None:
    entry = await one_entry(engines, doc)
    assert await confirm(engines, entry, "restricted", "anurag") == "confirmed"
    async with plain_session(engines[DbRole.OWNER]) as s:
        res = await s.execute(
            text("UPDATE document_legend_entries SET level = 'target' WHERE entry_id = :e"),
            {"e": entry},
        )
        assert res.rowcount == 0  # type: ignore[attr-defined]
    assert (await stored(engines, doc))[0].level == "restricted"
