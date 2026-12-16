"""reader_replies (ADR 0051): a page reader's reply is stored once, keyed by the document bytes and
the reader version, and never overwritten. GLOBAL documents only: no agency role reads or writes it.

Synthetic replies only (no carrier content). The guard tests are NEVER DELETED (docs/13, R1).
"""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories import reader_replies as rr
from core.hashing.hashes import raw_hash
from core.models.context import TenantContext
from tests.factories import make_tenant

pytestmark = pytest.mark.integration
REPLY = {"reading": {"sections": []}, "failure": None, "prompt_version": "v-1"}
AGENCY = (DbRole.API, DbRole.TENANT)


def key() -> str:
    return raw_hash(uuid4().bytes)  # a fresh raw_hash per test: the test database is shared


async def put(engines: Any, raw: str, replies: dict[tuple[int, str], Any], v: str = "r1") -> int:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        return await rr.insert_reader_replies(s, raw, v, replies)


async def got(engines: Any, raw: str, v: str = "r1") -> dict[tuple[int, str], Any]:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        return await rr.fetch_reader_replies(s, raw, v)


async def test_stored_replies_round_trip_by_bytes_and_reader_version(engines: Any) -> None:
    raw = key()
    replies = {(1, "sections"): REPLY, (1, "legend"): {**REPLY, "reading": {"legend": []}}}
    assert await put(engines, raw, replies) == 2
    assert await got(engines, raw) == replies
    assert await got(engines, raw, "r2") == {} and await got(engines, key()) == {}


async def test_a_stored_reader_reply_is_never_overwritten(engines: Any) -> None:
    raw = key()
    assert await put(engines, raw, {(1, "sections"): REPLY}) == 1
    other = {**REPLY, "prompt_version": "v-2"}
    assert await put(engines, raw, {(1, "sections"): other}) == 0
    assert await got(engines, raw) == {(1, "sections"): REPLY}


async def test_a_reader_other_than_sections_legend_or_tables_is_refused(engines: Any) -> None:
    # "tables" was the unknown example until ADR 0058 D4 (owner 2026-12-16) made it a stored half
    with pytest.raises(DBAPIError):
        await put(engines, key(), {(1, "rows"): REPLY})
    with pytest.raises(DBAPIError):  # a raw_hash is the SHA-256 hex of the bytes, nothing else
        await put(engines, "not-a-hash", {(1, "sections"): REPLY})


@pytest.mark.parametrize("role", AGENCY)
async def test_an_agency_role_cannot_read_reader_replies(engines: Any, role: DbRole) -> None:
    raw = key()
    await put(engines, raw, {(1, "sections"): REPLY})
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(engines[role], TenantContext(tenant)) as s:
            await rr.fetch_reader_replies(s, raw, "r1")


@pytest.mark.parametrize("role", AGENCY)
async def test_an_agency_role_cannot_write_reader_replies(engines: Any, role: DbRole) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(engines[role], TenantContext(tenant)) as s:
            await rr.insert_reader_replies(s, key(), "r1", {(1, "sections"): REPLY})


@pytest.mark.parametrize("role", [DbRole.API, DbRole.TENANT, DbRole.GLOBAL, DbRole.SERVICE])
@pytest.mark.parametrize(
    "sql", ["UPDATE reader_replies SET reply = '{}'::jsonb", "DELETE FROM reader_replies"]
)
async def test_no_app_role_can_update_or_delete_a_reader_reply(
    engines: Any, role: DbRole, sql: str
) -> None:
    raw = key()
    await put(engines, raw, {(1, "sections"): REPLY})
    with pytest.raises(DBAPIError, match="permission denied"):
        async with plain_session(engines[role]) as s:
            await s.execute(text(sql + " WHERE raw_hash = :r"), {"r": raw})
    assert await got(engines, raw) == {(1, "sections"): REPLY}
