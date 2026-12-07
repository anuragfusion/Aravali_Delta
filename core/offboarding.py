"""Tenant onboarding and offboarding (docs/13 "Deletion", ADR 0034).

Offboarding is a procedure, never a cascade, with one receipt per store in `audit_log` (which has no
FK to tenants, so receipts outlive the tenant). The tenants row goes LAST and carries the marker
`offboarding` until then, so a failure part-way leaves a row to resume from. Every step is idempotent:
running it again finishes the job. GLOBAL is refused.
"""

from sqlalchemy.ext.asyncio import AsyncEngine

from core.db import plain_session
from core.db.repositories import offboarding as repo
from core.models.context import GLOBAL, is_valid_tenant_id
from core.models.offboarding import (
    InvalidTenantIdError,
    OffboardReceipt,
    Ports,
    StoreReceipt,
    TenantExistsError,
    TenantIdRetiredError,
    TenantNotFoundError,
    TenantProtectedError,
)
from core.storage.ports import KeyManager

__all__ = [
    "Ports",
    "TenantExistsError",
    "TenantIdRetiredError",
    "TenantNotFoundError",
    "TenantProtectedError",
    "offboard_tenant",
    "onboard_tenant",
]


async def _receipt(engine: AsyncEngine, tenant: str, actor: str, r: StoreReceipt) -> StoreReceipt:
    detail = {"deleted": r.deleted, "before": r.before, "after": r.after}
    async with plain_session(engine) as s:
        await repo.insert_audit_receipt(s, tenant, actor, "offboard.step", r.store, detail)
    return r


async def _erase_tables(engine: AsyncEngine, tenant: str, actor: str) -> list[StoreReceipt]:
    """Every Postgres table in ONE transaction, in docs/13 order, with its receipt."""
    out = []
    async with plain_session(engine) as s:
        for table in repo.ERASE_ORDER:
            before = await repo.fetch_table_count(s, table, tenant)
            deleted = await repo.delete_tenant_rows(s, table, tenant)
            after = await repo.fetch_table_count(s, table, tenant)
            r = StoreReceipt(f"postgres.{table}", deleted, before, after)
            detail = {"deleted": deleted, "before": before, "after": after}
            await repo.insert_audit_receipt(s, tenant, actor, "offboard.step", r.store, detail)
            out.append(r)
    return out


async def offboard_tenant(
    engine: AsyncEngine, ports: Ports, tenant_id: str, actor: str
) -> OffboardReceipt:
    if tenant_id == GLOBAL:
        raise TenantProtectedError("GLOBAL is not a tenant and is never offboarded")
    async with plain_session(engine) as s:
        row = await repo.fetch_tenant_row(s, tenant_id)
        if row is None:
            raise TenantNotFoundError(tenant_id)
        kms_key = row[1]
        if row[0] != "offboarding":
            await repo.touch_tenant_status(s, tenant_id, "offboarding")
            await repo.insert_audit_receipt(s, tenant_id, actor, "offboard.started", "tenants", {})
    done = [
        await _receipt(engine, tenant_id, actor, StoreReceipt("cache", await ports.cache.erase_tenant(tenant_id))),
        await _receipt(engine, tenant_id, actor, StoreReceipt("gateway_keys", await ports.gateway_keys.revoke_tenant(tenant_id))),
    ]  # fmt: skip
    done += await _erase_tables(engine, tenant_id, actor)
    objects = await ports.objects.delete_tenant(tenant_id)
    done.append(await _receipt(engine, tenant_id, actor, StoreReceipt("object_storage", objects)))
    if kms_key:
        await ports.kms.revoke_key(kms_key)
    done.append(await _receipt(engine, tenant_id, actor, StoreReceipt("kms", 1 if kms_key else 0)))
    async with plain_session(engine) as s:
        gone = await repo.delete_tenant_row(s, tenant_id)
        await repo.insert_audit_receipt(s, tenant_id, actor, "tenant.offboarded", "tenants", {})
    done.append(StoreReceipt("tenants", gone))
    return OffboardReceipt(tenant_id, True, tuple(done))


async def onboard_tenant(
    engine: AsyncEngine, kms: KeyManager, tenant_id: str, name: str, country: str | None = "US"
) -> None:
    """A new active tenant: its row, its epoch row and its KMS key. An offboarded id is never reused."""
    if tenant_id == GLOBAL or not is_valid_tenant_id(tenant_id):
        raise InvalidTenantIdError("a tenant id is agy_ followed by lowercase letters and digits")
    async with plain_session(engine) as s:
        if await repo.fetch_tenant_row(s, tenant_id) is not None:
            raise TenantExistsError(tenant_id)
        if await repo.fetch_is_offboarded_id(s, tenant_id):
            raise TenantIdRetiredError(tenant_id)
    key = await kms.create_key(tenant_id)
    async with plain_session(engine) as s:
        await repo.insert_tenant(s, tenant_id, name, country, key)
        await repo.insert_audit_receipt(
            s, tenant_id, "onboarding", "tenant.onboarded", "tenants", {}
        )
