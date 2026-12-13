"""A printed line confirmed with SEVERAL line-of-business codes (migration 0043, owner ruling 2026-12-13).
Synthetic text only; the codes are read from the seeded reference table, never inserted or chosen for
meaning. Each code is an FK; set once, by a named human, through the definer function."""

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
from tests.integration.test_legend_lob import cname

pytestmark = pytest.mark.integration
ALLOWED = ("anurag",)
LOB = LegendCandidate(1, "lob", None, False, "printed-line-1", "Section: printed-line-1")
LEGEND = LegendCandidate(1, "legend", "*", False, "status-1", "Legend: * = status-1")


@pytest_asyncio.fixture
async def doc(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_document(s, GLOBAL, await make_source(s, GLOBAL))


@pytest_asyncio.fixture
async def codes(engines: Any) -> list[str]:
    """Two codes that exist in the reference table (the seeds load them); test codes, no meaning."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (await s.execute(
            text("SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 2")
        )).scalars().all()  # fmt: skip
    assert len(got) == 2, "the test database has too few lines_of_business rows (run the seeds)"
    return list(got)


async def add(engines: Any, doc: UUID, cand: LegendCandidate = LOB) -> UUID:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand]) == 1
    async with plain_session(engines[DbRole.SERVICE]) as s:
        found = [e for e in await legend.fetch_legend_entries(s, doc) if e.wording == cand.wording]
    return found[0].entry_id


async def confirm(engines: Any, entry: UUID, codes: list[str], who: str = "anurag") -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.touch_confirm_lob_codes(s, entry, codes, who, ALLOWED)


async def raw_confirm(engines: Any, entry: UUID, codes: list[str], who: str) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        sql = text("SELECT confirm_lob_entry_codes(:e, CAST(:c AS text[]), :r)")
        return str(await s.scalar(sql, {"e": entry, "c": codes, "r": who}))


async def child_codes(engines: Any, entry: UUID) -> list[str]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        sql = text("SELECT code FROM legend_entry_codes WHERE entry_id = :e ORDER BY code")
        return list((await s.execute(sql, {"e": entry})).scalars().all())


async def confirmed(engines: Any, doc: UUID) -> dict[tuple[int, str], tuple[str, ...]]:
    async with plain_session(engines[DbRole.GLOBAL]) as s:  # the ingest role reads them
        return await legend.fetch_confirmed_lob_codes(s, doc)


async def test_a_multi_code_confirm_writes_every_code_and_reads_back_confirmed(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    assert await confirmed(engines, doc) == {}  # unconfirmed: absent, never empty
    assert await confirm(engines, entry, codes) == "confirmed"
    assert await child_codes(engines, entry) == sorted(codes)
    assert await confirmed(engines, doc) == {(1, "printed-line-1"): tuple(sorted(codes))}


async def test_a_single_code_confirmation_reads_back_as_one_code(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await legend.touch_confirm_lob_entry(s, entry, codes[0], "anurag", ALLOWED) == (
            "confirmed"
        )
    assert await confirmed(engines, doc) == {(1, "printed-line-1"): (codes[0],)}


async def test_a_multi_code_confirm_by_a_blank_reviewer_is_refused(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    for who in ("", " anurag", "anurag "):
        assert await raw_confirm(engines, entry, codes, who) == "no_reviewer"
    assert await confirm(engines, entry, codes, "  ") == "not_allowed"
    assert await confirm(engines, entry, codes, "someone-else") == "not_allowed"  # the allowlist
    assert await child_codes(engines, entry) == [] and await confirmed(engines, doc) == {}


async def test_an_unknown_code_in_a_multi_code_confirm_is_refused_by_the_fk(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    with pytest.raises(IntegrityError) as exc:
        await confirm(engines, entry, [codes[0], "NOT_A_CODE_TEST"])
    assert cname(exc.value) == "legend_entry_codes_code_fkey"
    assert await child_codes(engines, entry) == [] and await confirmed(engines, doc) == {}


async def test_lob_codes_cannot_be_changed_once_confirmed(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    assert await confirm(engines, entry, codes) == "confirmed"
    assert await confirm(engines, entry, [codes[0]]) == "already_confirmed"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await legend.touch_confirm_lob_entry(s, entry, codes[1], "anurag", ALLOWED) == (
            "already_confirmed"
        )
    with pytest.raises(DBAPIError):  # not even the owner may add a code to a confirmed entry
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(text("INSERT INTO legend_entry_codes VALUES (:e, :c)"),
                            {"e": entry, "c": codes[0] + "x"})  # fmt: skip
    async with plain_session(engines[DbRole.OWNER]) as s:  # no UPDATE or DELETE policy: 0 rows
        upd = await s.execute(text("UPDATE legend_entry_codes SET code = :c WHERE entry_id = :e"),
                              {"e": entry, "c": codes[0]})  # fmt: skip
        dele = await s.execute(text("DELETE FROM legend_entry_codes WHERE entry_id = :e"),
                               {"e": entry})  # fmt: skip
        assert (upd.rowcount, dele.rowcount) == (0, 0)  # type: ignore[attr-defined]
    assert await child_codes(engines, entry) == sorted(codes)


async def test_a_multi_code_confirm_refuses_no_codes_an_unknown_entry_and_a_legend_entry(
    engines: Any, doc: UUID, codes: list[str]
) -> None:
    entry = await add(engines, doc)
    assert await confirm(engines, entry, []) == "no_codes"
    assert await confirm(engines, UUID(int=1), codes) == "unknown_entry"
    other = await add(engines, doc, LEGEND)
    assert await confirm(engines, other, codes) == "wrong_kind"
    assert await child_codes(engines, entry) == [] and await child_codes(engines, other) == []


async def test_the_multi_code_definer_functions_search_path_puts_pg_catalog_first(
    engines: Any,
) -> None:
    sql = "SELECT proconfig FROM pg_proc WHERE proname = 'confirm_lob_entry_codes'"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        conf = (await s.execute(text(sql))).scalars().all()
    assert conf == [["search_path=pg_catalog, public, pg_temp"]]
