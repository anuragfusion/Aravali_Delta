from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7

# The conflict target is the class_codes_identity index (migration 0003). A seeded code has no
# jurisdiction and no effective_from, so the COALESCEd columns are the empty and the 0001-01-01 values.
_UPSERT = text(
    """
    INSERT INTO class_codes
      (class_code_id, system, code, system_version, description, source, source_url, fetched_at)
    VALUES (:id, :system, :code, :system_version, :description, :source, :source_url, :fetched_at)
    ON CONFLICT (system, code, COALESCE(jurisdiction_code, ''), COALESCE(system_version, ''),
                 COALESCE(effective_from, DATE '0001-01-01'))
    DO UPDATE SET description = EXCLUDED.description, source = EXCLUDED.source,
                  source_url = EXCLUDED.source_url, fetched_at = EXCLUDED.fetched_at
    """
)


async def upsert_class_codes(session: AsyncSession, rows: Sequence[dict[str, Any]]) -> int:
    """Seed rows: system, code, system_version (None when the source does not say), description,
    source, source_url, fetched_at. Idempotent on the identity index; returns the rows sent."""
    await session.execute(_UPSERT, [{"id": uuid7(), **r} for r in rows])
    return len(rows)


async def fetch_class_code(session: AsyncSession, system: str, code: str) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                "SELECT system_version, description, source, source_url, fetched_at "
                "FROM class_codes WHERE system = :s AND code = :c"
            ),
            {"s": system, "c": code},
        )
    ).first()
    return dict(row._mapping) if row else None
