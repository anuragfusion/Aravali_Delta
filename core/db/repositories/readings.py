"""Cached model readings of carrier pages (ADR 0056, table page_readings). GLOBAL only."""

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7
from core.models.reading import ReadingKey

_SELECT = text(
    """
    SELECT reading FROM page_readings
    WHERE tenant_id = 'GLOBAL' AND kind = :kind AND page_key = :page_key
      AND reader_version = :reader_version AND read_no = :read_no
    """
)
_INSERT = text(
    """
    INSERT INTO page_readings (reading_id, tenant_id, kind, page_key, read_no, reader_version,
                               reading, created_at)
    VALUES (:reading_id, 'GLOBAL', :kind, :page_key, :read_no, :reader_version,
            CAST(:reading AS jsonb), :created_at)
    ON CONFLICT (tenant_id, kind, page_key, reader_version, read_no) DO NOTHING
    """
)


async def fetch_page_reading(session: AsyncSession, key: ReadingKey) -> dict[str, Any] | None:
    row = (await session.execute(_SELECT, key.__dict__)).first()
    return None if row is None else dict(row[0])


async def insert_page_reading(
    session: AsyncSession, key: ReadingKey, reading: dict[str, Any]
) -> bool:
    """True if this reading was kept; False if one was already kept under the same key (it stays)."""
    params = {**key.__dict__, "reading_id": uuid7(), "reading": json.dumps(reading),
              "created_at": datetime.now(UTC)}  # fmt: skip
    result = await session.execute(_INSERT, params)
    return bool(getattr(result, "rowcount", 0))
