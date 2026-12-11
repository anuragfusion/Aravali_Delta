"""document_legend_entries kind 'lob' (ADR 0050 addendum): the line a section prints, and the code a
named human confirms. Synthetic text only. `code` is a FK to lines_of_business: that table is the only
list of codes. Counts are deltas; every test makes its own document."""

from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories import legend
from core.enrichment.legend_candidates import LegendCandidate
from tests.factories import GLOBAL, make_document, make_source

pytestmark = pytest.mark.integration
ALLOWED = ("anurag",)
LOB = LegendCandidate(1, "lob", None, False, "printed-line-1", "Section: printed-line-1")
LEGEND = LegendCandidate(1, "legend", "*", False, "status-1", "Legend: * = status-1")
RAW = (
    "INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, kind, mark, "
    "wording, evidence{cols}) VALUES (gen_random_uuid(), :d, 'GLOBAL', 1, :k, :m, 'w', 'e'{vals})"
)


T = "document_legend_entries"


def cname(exc: Any) -> str | None:
    """Name of the violated constraint (asyncpg's error is the adapter's `__cause__`)."""
    for e in (exc.orig, getattr(exc.orig, "__cause__", None)):
        if getattr(e, "constraint_name", None):
            return str(e.constraint_name)
    return None


def raw(cols: str = "", vals: str = "") -> Any:
    return text(RAW.format(cols=cols, vals=vals))


@pytest_asyncio.fixture
async def doc(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_document(s, GLOBAL, await make_source(s, GLOBAL))


@pytest_asyncio.fixture
async def real_code(engines: Any) -> str:
    """A code that exists in the reference table (the seeds load it); read, never inserted here."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        code = await s.scalar(
            text("SELECT lob_code FROM lines_of_business ORDER BY lob_code LIMIT 1")
        )
    assert code, "the test database has no lines_of_business rows (run the seeds)"
    return str(code)


async def stored(engines: Any, doc: UUID) -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.fetch_legend_entries(s, doc)


async def add(engines: Any, doc: UUID, cand: LegendCandidate = LOB) -> UUID:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await legend.insert_legend_entries(s, doc, [cand]) == 1
    return (await stored(engines, doc))[0].entry_id


async def fn(engines: Any, sql: str, **p: Any) -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return str(await s.scalar(text(sql), p))


async def confirm_lob(engines: Any, entry: UUID, code: str, who: str = "anurag") -> str:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await legend.touch_confirm_lob_entry(s, entry, code, who, ALLOWED)


async def test_a_lob_entry_is_stored_without_a_code(engines: Any, doc: UUID) -> None:
    await add(engines, doc)
    (e,) = await stored(engines, doc)
    assert (e.kind, e.mark, e.wording) == ("lob", None, "printed-line-1")
    assert e.code is None and e.level is None and e.confirmed_by is None and e.confirmed_at is None


async def test_a_lob_entry_can_never_carry_a_level(engines: Any, doc: UUID) -> None:
    sql = raw(", level, confirmed_by, confirmed_at", ", 'target', 'anurag', now()")
    with pytest.raises(IntegrityError) as exc:
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(sql, {"d": doc, "k": "lob", "m": None})
    assert cname(exc.value) == f"{T}_lob_has_no_level"
    assert await stored(engines, doc) == []


async def test_a_legend_entry_can_never_carry_a_code(
    engines: Any, doc: UUID, real_code: str
) -> None:
    sql = raw(", code, confirmed_by, confirmed_at", ", :c, 'anurag', now()")
    for kind, mark in (("legend", "*"), ("heading", None)):
        with pytest.raises(IntegrityError) as exc:
            async with plain_session(engines[DbRole.OWNER]) as s:
                await s.execute(sql, {"d": doc, "k": kind, "m": mark, "c": real_code})
        assert cname(exc.value) == f"{T}_code_only_on_lob"
    assert await stored(engines, doc) == []


async def test_a_lob_code_is_set_once_by_the_definer_function(
    engines: Any, doc: UUID, real_code: str
) -> None:
    entry = await add(engines, doc)
    assert await confirm_lob(engines, entry, real_code) == "confirmed"
    (e,) = await stored(engines, doc)
    assert (e.code, e.level, e.confirmed_by) == (real_code, None, "anurag")
    assert e.confirmed_at is not None
    assert await confirm_lob(engines, entry, real_code) == "already_confirmed"
    # the owner's UPDATE policy no longer matches a confirmed row either
    async with plain_session(engines[DbRole.OWNER]) as s:
        res = await s.execute(
            text("UPDATE document_legend_entries SET code = NULL WHERE entry_id = :e"), {"e": entry}
        )
        assert res.rowcount == 0  # type: ignore[attr-defined]
    assert (await stored(engines, doc))[0].code == real_code


async def test_confirm_lob_entry_refuses_an_unknown_entry_and_a_blank_reviewer(
    engines: Any, doc: UUID, real_code: str
) -> None:
    entry = await add(engines, doc)
    q = "SELECT confirm_lob_entry(:e, :c, :w)"
    assert await fn(engines, q, e=UUID(int=7), c=real_code, w="anurag") == "unknown_entry"
    for who in ("", " anurag", "anurag "):
        assert await fn(engines, q, e=entry, c=real_code, w=who) == "no_reviewer"
    assert await fn(engines, q.replace(":w", "NULL"), e=entry, c=real_code) == "no_reviewer"
    assert (await stored(engines, doc))[0].code is None
    assert await confirm_lob(engines, entry, real_code, "someone-else") == "not_allowed"
    assert await confirm_lob(engines, entry, real_code, " ") == "not_allowed"
    assert (await stored(engines, doc))[0].code is None


async def test_confirm_lob_entry_refuses_a_legend_entry_as_wrong_kind(
    engines: Any, doc: UUID, real_code: str
) -> None:
    entry = await add(engines, doc, LEGEND)
    assert await confirm_lob(engines, entry, real_code) == "wrong_kind"
    (e,) = await stored(engines, doc)
    assert e.code is None and e.level is None and e.confirmed_by is None


async def test_confirm_legend_entry_refuses_a_lob_entry_as_wrong_kind(
    engines: Any, doc: UUID
) -> None:
    entry = await add(engines, doc)
    q = "SELECT confirm_legend_entry(:e, 'target', 'anurag')"
    assert await fn(engines, q, e=entry) == "wrong_kind"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        out = await legend.touch_confirm_legend_entry(s, entry, "target", "anurag", ALLOWED)
    assert out == "wrong_kind"
    (e,) = await stored(engines, doc)
    assert e.level is None and e.code is None and e.confirmed_by is None


async def test_a_code_not_in_lines_of_business_is_refused_by_the_database(
    engines: Any, doc: UUID
) -> None:
    entry = await add(engines, doc)
    with pytest.raises(IntegrityError) as exc:
        await confirm_lob(engines, entry, "ZZZ_NOT_A_LINE")
    assert cname(exc.value) == f"{T}_code_fkey"
    (e,) = await stored(engines, doc)
    assert e.code is None and e.confirmed_by is None


async def test_confirmed_by_and_confirmed_at_stay_together_with_a_code(
    engines: Any, doc: UUID, real_code: str
) -> None:
    bad = [
        (", code", ", :c", "confirmed_together"),  # a code with no confirmer
        (", code, confirmed_by", ", :c, 'anurag'", "confirmed_together"),  # no time
        (", confirmed_by, confirmed_at", ", 'anurag', now()", "confirmed_together"),  # no code
        (", code, confirmed_by, confirmed_at", ", :c, '  ', now()", "confirmed_by_check"),  # blank
    ]
    for cols, vals, name in bad:
        with pytest.raises(IntegrityError) as exc:
            async with plain_session(engines[DbRole.OWNER]) as s:
                await s.execute(raw(cols, vals), {"d": doc, "k": "lob", "m": None, "c": real_code})
        assert cname(exc.value) == f"{T}_{name}"
    assert await stored(engines, doc) == []


async def test_the_definer_functions_search_path_puts_pg_catalog_first(engines: Any) -> None:
    sql = "SELECT proconfig FROM pg_proc WHERE proname = :n"
    for name in ("confirm_lob_entry", "confirm_legend_entry"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            conf = (await s.execute(text(sql), {"n": name})).scalars().all()
        assert len(conf) == 1, name
        assert conf[0] == ["search_path=pg_catalog, public, pg_temp"], name


async def test_the_owner_role_can_still_edit_an_unconfirmed_row_but_never_a_confirmed_one(
    engines: Any, doc: UUID, real_code: str
) -> None:
    """Documents the accepted state (ADR 0050 addendum): aravali_owner is the table owner, a
    migration role and not a runtime credential. It may set `code` on an UNCONFIRMED lob row
    without the function; the owner UPDATE policy stops any edit of a CONFIRMED row."""
    entry = await add(engines, doc)
    upd = text(
        "UPDATE document_legend_entries SET code = :c, confirmed_by = 'owner-edit', "
        "confirmed_at = now() WHERE entry_id = :e"
    )
    async with plain_session(engines[DbRole.OWNER]) as s:
        assert (await s.execute(upd, {"c": real_code, "e": entry})).rowcount == 1  # type: ignore[attr-defined]
    assert (await stored(engines, doc))[0].code == real_code
    async with plain_session(engines[DbRole.SERVICE]) as s:
        doc2 = await make_document(s, GLOBAL, await make_source(s, GLOBAL))
    other = await add(engines, doc2)
    assert await confirm_lob(engines, other, real_code) == "confirmed"
    async with plain_session(engines[DbRole.OWNER]) as s:
        assert (await s.execute(upd, {"c": real_code, "e": other})).rowcount == 0  # type: ignore[attr-defined]
