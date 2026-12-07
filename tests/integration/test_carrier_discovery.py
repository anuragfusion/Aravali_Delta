"""Which carriers does a class and a state set concern? Exact SQL on appetite_rows, never chunks
(ADR 0010 G3). Capped, in a fixed order, and the cap says how many it cut. Real Postgres, request role;
every test uses its own class label so rows of other tests never match."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.db.repositories import resolution_inputs as q
from core.models.context import TenantContext
from tests.factories import GLOBAL, make_carrier
from tests.integration.test_route import put, two_tenants

pytestmark = pytest.mark.integration
TODAY = date(2026, 12, 7)


def fresh() -> str:
    return f"Fictitious class {uuid4().hex[:8]}"


async def discover(engines: Any, tenant: str, label: str, *juris: str, cap: int = 20) -> Any:
    async with tenant_session(engines[DbRole.API], TenantContext(tenant)) as s:
        return await q.fetch_carriers_for_class(s, label, list(juris), TODAY, cap)


async def more_carriers(engines: Any, n: int) -> list[UUID]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return [await make_carrier(s) for _ in range(n)]


async def test_a_carrier_with_a_row_for_the_class_and_state_is_found(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, car, label=label)
    assert await discover(engines, a, label, "US-TX") == ([car], 1)


async def test_other_classes_other_states_and_retired_chunks_are_not_matched(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, car, label=label, jur="US-OK")
    await put(engines, GLOBAL, car, label=fresh())
    await put(engines, GLOBAL, car, label=label, chunk_state="retired")
    assert await discover(engines, a, label, "US-TX") == ([], 0)


async def test_a_row_with_no_resolved_scope_or_an_exclusion_naming_the_state_still_matches(
    engines: Any,
) -> None:
    # resolution says scope_unresolved / not_written for these: discovery must not hide the carrier
    c1, c2 = await more_carriers(engines, 2)
    _, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, c1, label=label, jur=None)
    await put(engines, GLOBAL, c2, label=label, jur=None, excl=["US-TX"])
    got, matched = await discover(engines, a, label, "US-TX")
    assert (set(got), matched) == ({c1, c2}, 2)


async def test_one_agencys_level2_row_never_matches_for_another_agency(engines: Any) -> None:
    car, a, b = await two_tenants(engines)
    label = fresh()
    await put(engines, a, car, label=label)
    assert await discover(engines, a, label, "US-TX") == ([car], 1)
    assert await discover(engines, b, label, "US-TX") == ([], 0)


async def test_a_quarantined_level2_row_does_not_match(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, a, car, label=label, state="quarantined")
    assert await discover(engines, a, label, "US-TX") == ([], 0)


async def test_as_of_is_honoured(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, car, label=label, valid_to="2025-12-31")
    assert await discover(engines, a, label, "US-TX") == ([], 0)


async def test_the_class_label_matches_case_and_spacing_insensitively(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, car, label=label)
    assert (await discover(engines, a, f"  {label.upper()} ", "US-TX"))[1] == 1


async def test_the_cap_cuts_in_a_fixed_order_best_appetite_first_then_carrier_id(
    engines: Any,
) -> None:
    cars = await more_carriers(engines, 4)
    _, a, _ = await two_tenants(engines)
    label = fresh()
    for car, ap in zip(cars, ("declined", "acceptable", "target", "target"), strict=True):
        await put(engines, GLOBAL, car, label=label, appetite=ap)
    best_two = sorted(cars[2:])  # the two targets, by carrier id
    for _ in range(2):  # the same query twice cuts the same carriers
        got, matched = await discover(engines, a, label, "US-TX", cap=2)
        assert (got, matched) == (best_two, 4)
    full, _ = await discover(engines, a, label, "US-TX", cap=10)
    assert full == [*best_two, cars[1], cars[0]]  # the decline is matched, and last


async def test_a_carrier_is_counted_once_however_many_rows_it_has(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    label = fresh()
    await put(engines, GLOBAL, car, label=label)
    await put(engines, GLOBAL, car, label=label, jur="US-OK")
    await put(engines, a, car, label=label)
    assert await discover(engines, a, label, "US-TX", "US-OK") == ([car], 1)
