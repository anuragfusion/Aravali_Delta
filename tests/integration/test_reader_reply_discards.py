"""reader_reply_discards (migration 0045, ADR 0051 addendum): a stored reader reply leaves the cache only
through `discard_reader_reply`, which moves it whole into the discards table, named by a person with a
reason, in one statement. No role deletes a reply directly.

Synthetic replies only (no carrier content). The guard tests are NEVER DELETED (docs/13, R5).
"""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories import reader_replies as rr
from core.hashing.hashes import raw_hash
from core.models.context import TenantContext
from tests.factories import make_tenant

pytestmark = pytest.mark.integration
REPLY = {"reading": {"sections": [], "uncertain": []}, "failure": None, "prompt_version": "v-1"}
AGENCY = (DbRole.API, DbRole.TENANT)


def key() -> str:
    return raw_hash(uuid4().bytes)  # the test database is shared: a fresh raw_hash per test


def discard(raw: str, by: str = "person-a", reason: str = "looks like a miss") -> rr.Discard:
    return rr.Discard(raw, 1, "sections", "r1", by, reason)


async def stored(engines: Any) -> str:
    raw = key()
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await rr.insert_reader_replies(s, raw, "r1", {(1, "sections"): REPLY})
    return raw


async def cached(engines: Any, raw: str) -> dict[tuple[int, str], Any]:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        return await rr.fetch_reader_replies(s, raw, "r1")


async def discards(engines: Any, raw: str) -> list[Any]:
    sql = (
        "SELECT page, reader, reader_version, reply, discarded_by, reason, discarded_at "
        "FROM reader_reply_discards WHERE raw_hash = :r"
    )
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return list((await s.execute(text(sql), {"r": raw})).all())


async def test_a_discard_moves_the_whole_reply_and_a_second_discard_moves_nothing(
    engines: Any,
) -> None:
    raw = await stored(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await rr.delete_reader_reply_logged(s, discard(raw)) is True
    assert await cached(engines, raw) == {}
    ((page, reader, version, reply, by, reason, at),) = await discards(engines, raw)
    assert (page, reader, version, reply, by, reason) == (
        1, "sections", "r1", REPLY, "person-a", "looks like a miss",
    )  # fmt: skip
    assert at is not None
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert await rr.delete_reader_reply_logged(s, discard(raw)) is False
    assert len(await discards(engines, raw)) == 1


@pytest.mark.parametrize("by", ["", "   "])
async def test_a_discard_without_a_named_person_is_refused_by_the_check(
    engines: Any, by: str
) -> None:
    raw = await stored(engines)
    with pytest.raises(IntegrityError, match="discarded_by"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await rr.delete_reader_reply_logged(s, discard(raw, by=by))
    assert await cached(engines, raw) == {(1, "sections"): REPLY}  # nothing moved


@pytest.mark.parametrize("reason", ["", "  "])
async def test_a_discard_without_a_reason_is_refused_by_the_check(
    engines: Any, reason: str
) -> None:
    raw = await stored(engines)
    with pytest.raises(IntegrityError, match="reason"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await rr.delete_reader_reply_logged(s, discard(raw, reason=reason))
    assert await cached(engines, raw) == {(1, "sections"): REPLY}


@pytest.mark.parametrize("role", [DbRole.GLOBAL, DbRole.SERVICE, *AGENCY])
async def test_no_role_can_delete_a_reader_reply_directly(engines: Any, role: DbRole) -> None:
    raw = await stored(engines)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with plain_session(engines[role]) as s:
            await s.execute(text("DELETE FROM reader_replies WHERE raw_hash = :r"), {"r": raw})
    assert await cached(engines, raw) == {(1, "sections"): REPLY}


@pytest.mark.parametrize("role", [DbRole.GLOBAL, *AGENCY])
async def test_only_the_service_role_can_discard_a_reader_reply(engines: Any, role: DbRole) -> None:
    """Ingest never removes a reply, and no agency path reaches the GLOBAL cache (invariant 1)."""
    raw = await stored(engines)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with plain_session(engines[role]) as s:
            await rr.delete_reader_reply_logged(s, discard(raw))
    assert await cached(engines, raw) == {(1, "sections"): REPLY}


@pytest.mark.parametrize("role", [DbRole.GLOBAL, DbRole.SERVICE, *AGENCY])
@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO reader_reply_discards (raw_hash, page, reader, reader_version, reply, "
        "discarded_by, reason) VALUES (:r, 1, 'sections', 'r1', '{}'::jsonb, 'x', 'y')",
        "UPDATE reader_reply_discards SET reason = 'changed' WHERE raw_hash = :r",
        "DELETE FROM reader_reply_discards WHERE raw_hash = :r",
    ],
)
async def test_a_discard_record_is_written_only_by_the_function_and_never_changed(
    engines: Any, role: DbRole, sql: str
) -> None:
    raw = await stored(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await rr.delete_reader_reply_logged(s, discard(raw))
    with pytest.raises(DBAPIError, match="permission denied"):
        async with plain_session(engines[role]) as s:
            await s.execute(text(sql), {"r": raw})
    assert len(await discards(engines, raw)) == 1


@pytest.mark.parametrize("role", AGENCY)
async def test_an_agency_role_cannot_read_the_discards(engines: Any, role: DbRole) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(engines[role], TenantContext(tenant)) as s:
            await s.execute(text("SELECT 1 FROM reader_reply_discards"))


async def test_the_discard_functions_search_path_puts_pg_catalog_first(engines: Any) -> None:
    sql = "SELECT proconfig FROM pg_proc WHERE proname = 'discard_reader_reply'"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        conf = (await s.execute(text(sql))).scalars().all()
    assert conf == [["search_path=pg_catalog, public, pg_temp"]]
