"""docs/13: `test_tenant_deletion_removes_vectors_and_ledger_rows`. Offboarding erases one tenant's own
rows from every store and touches nobody else's. Never deleted."""

from typing import Any

import pytest
import pytest_asyncio

from core.config.settings import DbRole, Settings
from core.offboarding import Ports, offboard_tenant
from tests.integration.test_route import put
from tests.offboarding_helpers import FakeStores, counts
from tests.search_helpers import GLOBAL, World, axis

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def world(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    for who in ("a", "b", "g"):
        await w.add(who, f"{who} row one", axis(0))
        await w.add(who, f"{who} row two", axis(1))
    await put(engines, w.t["a"], w.carrier, label="Fictitious class a")
    await put(engines, w.t["b"], w.carrier, label="Fictitious class b")
    return w


def ports(stores: FakeStores) -> Ports:
    return Ports(cache=stores, gateway_keys=stores, objects=stores, kms=stores)


async def test_tenant_deletion_removes_vectors_and_ledger_rows(world: Any, engines: Any) -> None:
    a, b = world.t["a"], world.t["b"]
    before = {k: await counts(engines, k) for k in (a, b, GLOBAL)}
    assert before[a]["vector_store"] == 2 and before[a]["chunk_ledger"] >= 2
    assert before[a]["appetite_rows"] >= 1

    receipt = await offboard_tenant(engines[DbRole.SERVICE], ports(FakeStores()), a, "ops-1")

    after = {k: await counts(engines, k) for k in (a, b, GLOBAL)}
    assert {t: n for t, n in after[a].items() if n and t != "audit_log"} == {}
    assert after[b] == before[b]  # another agency: not one row fewer
    assert after[GLOBAL] == before[GLOBAL]  # GLOBAL is never touched
    assert after[a]["audit_log"] > 0  # the receipts outlive the tenant row
    assert receipt.tenant_id == a and receipt.completed
