"""The holdout harness's `carrier_id_by_name` (harness-only, ADR 0010 G3): an exact, case-insensitive name; two carriers sharing a name is no
answer, never a guess between them. Fictitious names only."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.models.ids import uuid7
from tests.probe.run_holdout import carrier_id_by_name

pytestmark = pytest.mark.integration


async def add(engines: Any, name: str) -> Any:
    cid = uuid7()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("INSERT INTO carriers (carrier_id, name, country) VALUES (:c, :n, 'US')"),
            {"c": cid, "n": name},
        )
    return cid


async def lookup(engines: Any, name: str) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await carrier_id_by_name(s, name)


async def test_a_name_finds_its_carrier_whatever_the_case_and_outer_spaces(engines: Any) -> None:
    name = f"carrier-{uuid4().hex[:8]}"
    cid = await add(engines, name)
    assert await lookup(engines, f"  {name.upper()} ") == cid


async def test_an_unknown_name_is_none(engines: Any) -> None:
    assert await lookup(engines, f"carrier-{uuid4().hex}") is None


async def test_two_carriers_with_one_name_is_none_never_a_guess(engines: Any) -> None:
    name = f"carrier-{uuid4().hex[:8]}"
    await add(engines, name)
    await add(engines, name.upper())
    assert await lookup(engines, name) is None
