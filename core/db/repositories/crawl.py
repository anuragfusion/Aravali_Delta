"""The one-time fetcher's reads and writes (ops/fetch_sources.py, global role)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7

GLOBAL = "GLOBAL"
FETCHABLE = ("active", "degraded")  # blocked, parked, halted and disabled are never taken


@dataclass(frozen=True)
class FetchTarget:
    source_id: UUID
    url: str
    expected_format: str | None  # NULL: registered before the source list; not fetched
    consecutive_failures: int
    has_document: bool


async def fetch_fetch_targets(session: AsyncSession, carrier_name: str) -> list[FetchTarget]:
    rows = await session.execute(
        text(
            "SELECT s.source_id, s.url, s.expected_format, s.consecutive_failures, "
            "EXISTS (SELECT 1 FROM documents d WHERE d.source_id = s.source_id) "
            "FROM sources_registry s JOIN carriers k USING (carrier_id) "
            "WHERE s.tenant_id = :t AND k.name = :n AND s.status = ANY(:ok) AND s.url IS NOT NULL "
            "ORDER BY s.url"
        ),
        {"t": GLOBAL, "n": carrier_name, "ok": list(FETCHABLE)},
    )
    return [FetchTarget(*r) for r in rows]


async def insert_crawl_attempt(
    session: AsyncSession,
    source_id: UUID,
    status: str,
    started_at: datetime,
    size: int | None,
) -> None:
    """No etag: nothing reads one from an attempt (no conditional requests; unchanged bytes noop)."""
    await session.execute(
        text(
            "INSERT INTO crawl_attempts (attempt_id, tenant_id, source_id, status, etag, bytes, "
            "started_at, finished_at) VALUES (:a, :t, :s, :st, NULL, :b, :n, now())"
        ),
        {
            "a": uuid7(),
            "t": GLOBAL,
            "s": source_id,
            "st": status,
            "b": size,
            "n": started_at,
        },
    )


async def touch_source_fetch_result(
    session: AsyncSession,
    source_id: UUID,
    status: str | None,
    failures: int,
    *,
    robots_allowed: bool,
) -> None:
    """status None keeps the current one. A source halted or disabled since it was taken is left alone."""
    await session.execute(
        text(
            "UPDATE sources_registry SET status = coalesce(:st, status), consecutive_failures = :f, "
            "robots_allowed = :r WHERE source_id = :s AND status = ANY(:ok)"
        ),
        {
            "s": source_id,
            "st": status,
            "f": failures,
            "r": robots_allowed,
            "ok": [*FETCHABLE, "blocked"],
        },  # fmt: skip
    )
