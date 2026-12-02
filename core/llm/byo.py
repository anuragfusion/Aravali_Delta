"""Tenant-supplied models: add, switch, replace key, remove (docs/decisions/0011).

Ordering is the point of this module. LiteLLM and Postgres cannot share a transaction, so each
operation is arranged so a crash in the middle leaves the tenant with a working state:
- add: register -> test call -> insert. A failed test or insert removes the registration again.
- replace key: register NEW -> test -> swap in the row -> remove OLD. The tenant is never left
  pointing at a model that has no key.
- remove: delete from LiteLLM first, then the row. If LiteLLM is down the row stays and the
  request fails, so a retry is possible and no key is orphaned silently.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx
import structlog

from core.config.catalog import BYO_TASKS, Catalog, CatalogEntry
from core.config.settings import Settings
from core.config.tasks import Task
from core.db import AsyncEngine, tenant_session
from core.db.repositories import tenant_models as repo
from core.llm.credentials import ModelCredentials, validate_credentials
from core.llm.errors import (
    GatewayError,
    ModelLimitError,
    ModelNotFoundError,
    UnknownCatalogEntryError,
)
from core.llm.tenant_models import (
    build_litellm_params,
    new_alias,
    probe_model,
    register_tenant_model,
    remove_tenant_model,
)
from core.models.context import TenantContext
from core.models.ids import uuid7
from core.models.tenant_models import TenantModelRow

log = structlog.get_logger()


@dataclass(frozen=True)
class ByoContext:
    engine: AsyncEngine
    http: httpx.AsyncClient
    settings: Settings
    catalog: Catalog


@dataclass(frozen=True)
class AddModel:
    task: Task
    catalog_id: str
    label: str
    creds: ModelCredentials
    activate: bool = False


def _entry(bc: ByoContext, task: Task, catalog_id: str) -> CatalogEntry:
    entry = bc.catalog.entry(catalog_id)
    if task not in BYO_TASKS or task not in bc.catalog.tasks or entry is None:
        raise UnknownCatalogEntryError("that model is not offered for this task")
    return entry


async def _register_and_probe(
    bc: ByoContext, tenant_id: str, task: Task, entry: CatalogEntry, creds: ModelCredentials
) -> tuple[str, str]:
    registered = await register_tenant_model(
        bc.http, bc.settings, new_alias(tenant_id, task), build_litellm_params(entry, creds)
    )
    try:
        await probe_model(bc.http, bc.settings, registered.alias)
    except BaseException:
        await _remove_quietly(bc, registered.litellm_model_id)
        raise
    return registered.alias, registered.litellm_model_id


async def _remove_quietly(bc: ByoContext, litellm_model_id: str) -> None:
    try:
        await remove_tenant_model(bc.http, bc.settings, litellm_model_id)
    except GatewayError:
        # An orphan holds a tenant's encrypted key. Surfaced loudly so it can be cleaned up.
        log.error("byo_orphaned_litellm_model", litellm_model_id=litellm_model_id)


async def byo_list(bc: ByoContext, ctx: TenantContext) -> list[TenantModelRow]:
    async with tenant_session(bc.engine, ctx) as s:
        return await repo.fetch_tenant_models(s, ctx.tenant_id)


async def byo_add(bc: ByoContext, ctx: TenantContext, req: AddModel) -> TenantModelRow:
    entry = _entry(bc, req.task, req.catalog_id)
    validate_credentials(entry, req.creds)
    async with tenant_session(bc.engine, ctx) as s:
        if await repo.fetch_model_count(s, ctx.tenant_id) >= bc.settings.max_tenant_models:
            raise ModelLimitError(f"at most {bc.settings.max_tenant_models} saved models")
    alias, litellm_id = await _register_and_probe(bc, ctx.tenant_id, req.task, entry, req.creds)
    now = datetime.now(UTC)
    row = TenantModelRow(
        uuid7(), ctx.tenant_id, req.task.value, entry.id, req.label, alias, litellm_id,
        False, now, now,
    )  # fmt: skip
    try:
        async with tenant_session(bc.engine, ctx) as s:
            await repo.insert_tenant_model(s, row)
            if req.activate:
                await repo.touch_deactivate_task(s, ctx.tenant_id, row.task)
                await repo.touch_activate_model(s, ctx.tenant_id, row.model_row_id)
    except BaseException:
        await _remove_quietly(bc, litellm_id)
        raise
    return TenantModelRow(**{**row.__dict__, "is_active": req.activate})


async def _fetch_or_raise(bc: ByoContext, ctx: TenantContext, model_row_id: UUID) -> TenantModelRow:
    async with tenant_session(bc.engine, ctx) as s:
        row = await repo.fetch_tenant_model(s, ctx.tenant_id, model_row_id)
    if row is None:
        raise ModelNotFoundError("no such saved model")  # also what another tenant's id looks like
    return row


async def byo_activate(bc: ByoContext, ctx: TenantContext, model_row_id: UUID) -> None:
    row = await _fetch_or_raise(bc, ctx, model_row_id)
    async with tenant_session(
        bc.engine, ctx
    ) as s:  # one transaction: never two active, never a gap
        await repo.touch_deactivate_task(s, ctx.tenant_id, row.task)
        await repo.touch_activate_model(s, ctx.tenant_id, row.model_row_id)


async def byo_deactivate(bc: ByoContext, ctx: TenantContext, task: Task) -> None:
    if task not in BYO_TASKS:
        raise UnknownCatalogEntryError("tenant models exist for extract and classify only")
    async with tenant_session(bc.engine, ctx) as s:
        await repo.touch_deactivate_task(s, ctx.tenant_id, task.value)


async def byo_replace_key(
    bc: ByoContext, ctx: TenantContext, model_row_id: UUID, creds: ModelCredentials
) -> None:
    row = await _fetch_or_raise(bc, ctx, model_row_id)
    entry = _entry(bc, Task(row.task), row.catalog_id)
    validate_credentials(entry, creds)
    alias, litellm_id = await _register_and_probe(bc, ctx.tenant_id, Task(row.task), entry, creds)
    try:
        async with tenant_session(bc.engine, ctx) as s:
            await repo.touch_replace_registration(
                s, ctx.tenant_id, row.model_row_id, alias, litellm_id
            )
    except BaseException:
        await _remove_quietly(bc, litellm_id)
        raise
    await _remove_quietly(bc, row.litellm_model_id)


async def byo_remove(bc: ByoContext, ctx: TenantContext, model_row_id: UUID) -> None:
    row = await _fetch_or_raise(bc, ctx, model_row_id)
    await remove_tenant_model(bc.http, bc.settings, row.litellm_model_id)  # raises: row is kept
    async with tenant_session(bc.engine, ctx) as s:
        await repo.delete_tenant_model(s, ctx.tenant_id, row.model_row_id)
