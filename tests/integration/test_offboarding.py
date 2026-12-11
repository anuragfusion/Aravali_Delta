"""Offboarding as an ordered, resumable procedure with a receipt per store (docs/13, ADR 0034)."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.offboarding import ERASE_ORDER
from core.offboarding import (
    OnboardPorts,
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
    # receipts outlive the tenant; the row goes last; legend entries are GLOBAL-only (CHECK) and
    # GLOBAL is never offboarded, so no role may delete them (ADR 0050)
    not_erased = {"audit_log", "tenants", "document_legend_entries"}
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


def onboard_ports(stores: FakeStores) -> OnboardPorts:
    return OnboardPorts(kms=stores, keys=stores, limits=(60, Decimal("5.00")))


async def key_rows(engines: Any, tenant: str) -> list[tuple[str, str]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        q = text("SELECT task, key_hash FROM virtual_keys WHERE tenant_id = :t ORDER BY task")
        return [tuple(r) for r in await s.execute(q, {"t": tenant})]


async def test_onboarding_creates_an_active_tenant_with_its_epoch_row_key_and_virtual_keys(
    engines: Any,
) -> None:
    stores, tid = FakeStores(), "agy_onb" + uuid4().hex[:8]
    keys = await onboard_tenant(engines[DbRole.SERVICE], onboard_ports(stores), tid, "Fictitious")
    assert await tenant_status(engines, tid) == "active"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        q = text("SELECT count(*) FROM corpus_epochs WHERE scope_key = :t")
        assert (await s.execute(q, {"t": tid})).scalar_one() == 1
    # the caller gets the secrets once; the database holds only their hashes
    assert {k.task for k in keys} == {"classify", "extract"}
    assert await key_rows(engines, tid) == [
        ("classify", f"hash-classify-{tid}"), ("extract", f"hash-extract-{tid}"),
    ]  # fmt: skip
    async with plain_session(engines[DbRole.SERVICE]) as s:
        dump = (
            await s.execute(
                text("SELECT string_agg(key_hash, ',') FROM virtual_keys WHERE tenant_id = :t"),
                {"t": tid},
            )
        ).scalar_one()
    assert "sk-" not in dump


async def test_a_gateway_failure_leaves_no_tenant_and_revokes_what_it_may_have_made(
    engines: Any,
) -> None:
    stores, tid = FakeStores(fail_provision=True), "agy_onb" + uuid4().hex[:8]
    with pytest.raises(ConnectionError):
        await onboard_tenant(engines[DbRole.SERVICE], onboard_ports(stores), tid, "Fictitious")
    assert await tenant_status(engines, tid) is None  # a tenant that cannot work is never created
    assert await key_rows(engines, tid) == []
    assert f"keys:{tid}" in stores.calls  # keys the gateway may have made are revoked


async def test_an_id_that_was_offboarded_can_never_be_onboarded_again(
    world: Any, engines: Any
) -> None:
    from core.offboarding import TenantExistsError, TenantIdRetiredError

    a = world.t["a"]
    with pytest.raises(TenantExistsError):
        await onboard_tenant(engines[DbRole.SERVICE], onboard_ports(FakeStores()), a, "again")
    await offboard_tenant(engines[DbRole.SERVICE], ports(FakeStores()), a, "ops-1")
    with pytest.raises(TenantIdRetiredError):  # old receipts must never read as the new agency's
        await onboard_tenant(
            engines[DbRole.SERVICE], onboard_ports(FakeStores()), a, "someone else"
        )
