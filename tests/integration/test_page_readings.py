"""ADR 0056: the `structure` task can be billed, and `page_readings` keeps a model's reading of a carrier
page once per reader version: GLOBAL only, never rewritten, unseen by agency roles. Real Postgres."""

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.readings import fetch_page_reading, insert_page_reading
from core.db.repositories.spend import insert_spend
from core.models.ids import uuid7
from core.models.reading import ReadingKey
from core.models.spend import SpendRecord

pytestmark = pytest.mark.integration

KEY = ReadingKey("page", "a" * 64, "r0123456789ab", 1)


def spend(task: str) -> SpendRecord:
    return SpendRecord(
        uuid7(), "GLOBAL", uuid7(), task, "structure", 10, 20, Decimal("0.007"), "USD"
    )


async def test_a_structure_call_is_billed_and_an_undocumented_task_is_still_refused(
    engines: Any,
) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await insert_spend(s, spend("structure"))
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await insert_spend(s, spend("answer"))


async def test_a_reading_is_kept_once_and_found_by_its_key(engines: Any) -> None:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await fetch_page_reading(s, KEY) is None
        assert await insert_page_reading(s, KEY, {"tables": [], "lists": []}) is True
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await insert_page_reading(s, KEY, {"tables": ["second"]}) is False  # the first stays
        assert await fetch_page_reading(s, KEY) == {"tables": [], "lists": []}
        other = ReadingKey("page", "a" * 64, "r0123456789ab", 2)
        assert await fetch_page_reading(s, other) is None


async def test_a_reading_is_never_a_tenants(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(
                text(
                    "INSERT INTO page_readings (reading_id, tenant_id, kind, page_key, read_no,"
                    " reader_version, reading, created_at) VALUES (:i, 'agy_someone', 'page', :k, 1,"
                    " 'r0', '{}'::jsonb, now())"
                ),
                {"i": uuid7(), "k": "b" * 64},
            )


async def test_a_reading_is_never_rewritten_and_agency_roles_cannot_see_it(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        cases = [("aravali_global", "UPDATE"), ("aravali_global", "DELETE"),
                 ("aravali_api", "SELECT"), ("aravali_tenant", "SELECT")]  # fmt: skip
        for role, priv in cases:
            got = await s.execute(
                text(f"SELECT has_table_privilege(:r, 'page_readings', '{priv}')"), {"r": role}
            )
            assert got.scalar() is False, (role, priv)


async def test_the_kind_and_the_read_number_are_checked(engines: Any) -> None:
    for kind, read_no in (("summary", 1), ("page", 0)):
        with pytest.raises((IntegrityError, DBAPIError)):
            async with plain_session(engines[DbRole.GLOBAL]) as s:
                await insert_page_reading(s, ReadingKey(kind, "c" * 64, "r0", read_no), {})
