"""Offboarding as an ordered, resumable procedure with a receipt per store (docs/13, ADR 0034)."""

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.offboarding import ERASE_ORDER
from core.offboarding import (
    Ports,
    TenantNotFoundError,
    TenantProtectedError,
    offboard_tenant,
    onboard_tenant,
)
from tests.integration.test_route import put
from tests.offboarding_helpers import FakeStores, tenant_tables
from tests.search_helpers import GLOBAL, World, axis

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def world(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    await w.add("a", "a row", axis(0))
    await put(engines, w.t["a"], w.carrier, label="Fictitious class")
    return w


def ports(stores: FakeStores) -> Ports:
    return Ports(cache=stores, gateway_keys=stores, objects=stores, kms=stores)


async def audit(engines: Any, tenant: str) -> list[tuple[str, str | None]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        rows = await s.execute(
            text(
                "SELECT action, store FROM audit_log WHERE tenant_id = :t ORDER BY created_at, audit_id"
            ),
            {"t": tenant},
        )
        return [tuple(r) for r in rows]


async def tenant_status(engines: Any, tenant: str) -> str | None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        q = text("SELECT status FROM tenants WHERE tenant_id = :t")
        return (await s.execute(q, {"t": tenant})).scalar_one_or_none()


async def test_the_erase_list_covers_every_table_with_a_tenant_id_column(engines: Any) -> None:
    # the class of bug: a table added later that offboarding silently leaves behind
    not_erased = {"audit_log", "tenants"}  # receipts outlive the tenant; the row goes last
    assert set(await tenant_tables(engines)) - not_erased == set(ERASE_ORDER)
    assert len(ERASE_ORDER) == len(set(ERASE_ORDER))


async def test_the_service_role_may_delete_from_every_table_it_erases(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for table in [*ERASE_ORDER, "tenants"]:
            q = text("SELECT has_table_privilege('aravali_service', :t, 'DELETE')")
            assert (await s.execute(q, {"t": table})).scalar_one(), table


async def test_global_is_refused_and_nothing_is_written(engines: Any) -> None:
    stores = FakeStores()
    with pytest.raises(TenantProtectedError):
        await offboard_tenant(engines[DbRole.SERVICE], ports(stores), GLOBAL, "ops-1")
    assert stores.calls == [] and await audit(engines, GLOBAL) == []
    assert await tenant_status(engines, GLOBAL) == "active"


async def test_an_unknown_tenant_is_refused(engines: Any) -> None:
    with pytest.raises(TenantNotFoundError):
        await offboard_tenant(engines[DbRole.SERVICE], ports(FakeStores()), "agy_nobodyhere", "o")


async def test_every_store_gets_a_receipt_and_the_tenant_row_goes_last(
    world: Any, engines: Any
) -> None:
    a, stores = world.t["a"], FakeStores()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE tenants SET kms_key_id = 'key-a' WHERE tenant_id = :t"), {"t": a}
        )
    receipt = await offboard_tenant(engines[DbRole.SERVICE], ports(stores), a, "ops-1")
    assert stores.calls == [f"cache:{a}", f"keys:{a}", f"objects:{a}", "kms:key-a"]
    seen = {store for _, store in await audit(engines, a)}
    assert {"cache", "gateway_keys", "object_storage", "kms", "tenants"} <= seen
    assert {f"postgres.{t}" for t in ERASE_ORDER} <= seen
    assert await tenant_status(engines, a) is None  # the row is gone
    last = (await audit(engines, a))[-1]
    assert last == ("tenant.offboarded", "tenants")
    assert {r.store: r.deleted for r in receipt.stores}["cache"] == 3


async def test_a_failure_part_way_leaves_it_resumable_not_half_forgotten(
    world: Any, engines: Any
) -> None:
    a, stores = world.t["a"], FakeStores(fail_objects_once=True)
    with pytest.raises(ConnectionError):
        await offboard_tenant(engines[DbRole.SERVICE], ports(stores), a, "ops-1")
    assert (
        await tenant_status(engines, a) == "offboarding"
    )  # the marker survives, so a retry finds it
    again = await offboard_tenant(engines[DbRole.SERVICE], ports(stores), a, "ops-1")
    assert again.completed and await tenant_status(engines, a) is None


async def test_onboarding_creates_an_active_tenant_with_its_epoch_row_and_key(engines: Any) -> None:
    stores = FakeStores()
    tid = "agy_onb" + __import__("uuid").uuid4().hex[:8]
    await onboard_tenant(engines[DbRole.SERVICE], stores_as_kms(stores), tid, "Fictitious Agency")
    assert await tenant_status(engines, tid) == "active"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        q = text("SELECT count(*) FROM corpus_epochs WHERE scope_key = :t")
        assert (await s.execute(q, {"t": tid})).scalar_one() == 1


def stores_as_kms(stores: FakeStores) -> Any:
    class Kms:
        async def create_key(self, tenant_id: str) -> str:
            return f"key-{tenant_id}"

    return Kms()


async def test_an_id_that_was_offboarded_can_never_be_onboarded_again(
    world: Any, engines: Any
) -> None:
    from core.offboarding import TenantExistsError, TenantIdRetiredError

    a = world.t["a"]
    with pytest.raises(TenantExistsError):
        await onboard_tenant(engines[DbRole.SERVICE], stores_as_kms(FakeStores()), a, "again")
    await offboard_tenant(engines[DbRole.SERVICE], ports(FakeStores()), a, "ops-1")
    with pytest.raises(TenantIdRetiredError):  # old receipts must never read as the new agency's
        await onboard_tenant(
            engines[DbRole.SERVICE], stores_as_kms(FakeStores()), a, "someone else"
        )
