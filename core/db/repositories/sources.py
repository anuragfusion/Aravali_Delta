from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import SourceRow


async def fetch_try_source_lock(session: AsyncSession, source_id: UUID) -> bool:
    """One crawl per source at a time: two overlapping crawls would confirm each other."""
    got = await session.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": str(source_id)}
    )
    return bool(got)


async def fetch_source(session: AsyncSession, source_id: UUID) -> SourceRow | None:
    row = (
        await session.execute(
            text(
                "SELECT source_id, tenant_id, source_type, carrier_id, status "
                "FROM sources_registry WHERE source_id = :s"
            ),
            {"s": source_id},
        )
    ).first()
    return None if row is None else SourceRow(*row)


async def touch_source_crawled(session: AsyncSession, source_id: UUID, now: datetime) -> None:
    await session.execute(
        text(
            "UPDATE sources_registry SET last_crawled_at = :n, consecutive_failures = 0 "
            "WHERE source_id = :s"
        ),
        {"s": source_id, "n": now},
    )


async def touch_source_changed(
    session: AsyncSession,
    source_id: UUID,
    now: datetime,
    etag: str | None,
    last_modified: str | None,
) -> None:
    await session.execute(
        text(
            "UPDATE sources_registry SET last_crawled_at = :n, last_changed_at = :n, "
            "consecutive_failures = 0, etag = :e, last_modified = :m WHERE source_id = :s"
        ),
        {"s": source_id, "n": now, "e": etag, "m": last_modified},
    )


async def touch_source_halted(session: AsyncSession, source_id: UUID) -> None:
    """Status only: the halt stores no hash, etag or last_changed_at (docs/04)."""
    await session.execute(
        text("UPDATE sources_registry SET status = 'halted' WHERE source_id = :s"), {"s": source_id}
    )
