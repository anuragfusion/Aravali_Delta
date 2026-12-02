"""SQL for tenant_models. Every query names the tenant explicitly AND runs under RLS: either
alone would be enough, both mean a bug in one is not a leak."""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.tenant_models import TenantModelRow

_COLS = (
    "model_row_id, tenant_id::text AS tenant_id, task, catalog_id, label, alias, "
    "litellm_model_id, is_active, created_at, verified_at"
)


def _row(r: Any) -> TenantModelRow:
    return TenantModelRow(**r._mapping)


async def insert_tenant_model(session: AsyncSession, row: TenantModelRow) -> None:
    await session.execute(
        text(
            """
            INSERT INTO tenant_models (model_row_id, tenant_id, task, catalog_id, label, alias,
              litellm_model_id, is_active, created_at, verified_at)
            VALUES (:model_row_id, :tenant_id, :task, :catalog_id, :label, :alias,
              :litellm_model_id, :is_active, :created_at, :verified_at)
            """
        ),
        row.__dict__,
    )


async def fetch_tenant_models(session: AsyncSession, tenant_id: str) -> list[TenantModelRow]:
    result = await session.execute(
        text(f"SELECT {_COLS} FROM tenant_models WHERE tenant_id = :t ORDER BY task, created_at"),
        {"t": tenant_id},
    )
    return [_row(r) for r in result]


async def fetch_tenant_model(
    session: AsyncSession, tenant_id: str, model_row_id: UUID
) -> TenantModelRow | None:
    result = await session.execute(
        text(f"SELECT {_COLS} FROM tenant_models WHERE tenant_id = :t AND model_row_id = :id"),
        {"t": tenant_id, "id": model_row_id},
    )
    row = result.first()
    return _row(row) if row else None


async def fetch_active_alias(session: AsyncSession, tenant_id: str, task: str) -> str | None:
    result = await session.execute(
        text("SELECT alias FROM tenant_models WHERE tenant_id = :t AND task = :task AND is_active"),
        {"t": tenant_id, "task": task},
    )
    return result.scalar_one_or_none()


async def fetch_model_count(session: AsyncSession, tenant_id: str) -> int:
    result = await session.execute(
        text("SELECT count(*) FROM tenant_models WHERE tenant_id = :t"), {"t": tenant_id}
    )
    return int(result.scalar_one())


async def touch_deactivate_task(session: AsyncSession, tenant_id: str, task: str) -> None:
    await session.execute(
        text(
            "UPDATE tenant_models SET is_active = false "
            "WHERE tenant_id = :t AND task = :task AND is_active"
        ),
        {"t": tenant_id, "task": task},
    )


async def touch_activate_model(session: AsyncSession, tenant_id: str, model_row_id: UUID) -> None:
    """Caller deactivates the task first, in the same transaction (one active per task)."""
    await session.execute(
        text(
            "UPDATE tenant_models SET is_active = true WHERE tenant_id = :t AND model_row_id = :id"
        ),
        {"t": tenant_id, "id": model_row_id},
    )


async def touch_replace_registration(
    session: AsyncSession, tenant_id: str, model_row_id: UUID, alias: str, litellm_model_id: str
) -> None:
    await session.execute(
        text(
            "UPDATE tenant_models SET alias = :alias, litellm_model_id = :lid, verified_at = now() "
            "WHERE tenant_id = :t AND model_row_id = :id"
        ),
        {"t": tenant_id, "id": model_row_id, "alias": alias, "lid": litellm_model_id},
    )


async def delete_tenant_model(session: AsyncSession, tenant_id: str, model_row_id: UUID) -> None:
    await session.execute(
        text("DELETE FROM tenant_models WHERE tenant_id = :t AND model_row_id = :id"),
        {"t": tenant_id, "id": model_row_id},
    )
