from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7

_INSERT = text(
    """
    INSERT INTO virtual_keys (key_id, tenant_id, task, key_hash, rpm_limit,
                              daily_budget, budget_currency, status, created_at)
    VALUES (:key_id, :tenant_id, :task, :key_hash, :rpm_limit,
            :daily_budget, 'USD', 'active', now())
    """
)
_REVOKE = text(
    """
    UPDATE virtual_keys SET status = 'revoked', revoked_at = now()
    WHERE tenant_id = :tenant_id AND status = 'active'
    """
)


async def insert_virtual_key(
    session: AsyncSession,
    *,
    tenant_id: str,
    task: str,
    key_hash: str,
    limits: tuple[int, Decimal],
) -> None:
    """Stores a hash of the key, never the key: the secret lives with the caller's secret store."""
    rpm_limit, daily_budget = limits
    await session.execute(
        _INSERT,
        {
            "key_id": uuid7(),
            "tenant_id": tenant_id,
            "task": task,
            "key_hash": key_hash,
            "rpm_limit": rpm_limit,
            "daily_budget": daily_budget,
        },
    )


async def touch_revoke_virtual_keys(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(_REVOKE, {"tenant_id": tenant_id})
