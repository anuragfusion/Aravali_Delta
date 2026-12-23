from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7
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
                "SELECT source_id, tenant_id, source_type, carrier_id, status, "
                "reader_switched_at IS NOT NULL FROM sources_registry WHERE source_id = :s"
            ),
            {"s": source_id},
        )
    ).first()
    return None if row is None else SourceRow(*row)


async def touch_source_reader_switch(
    session: AsyncSession, source_id: UUID, reviewer: str | None
) -> bool:
    """Switch a GLOBAL source to the page reader, naming who did it; `reviewer` None undoes it
    (ADR 0057). False when no GLOBAL source has that id. The CHECK refuses a blank name."""
    result = await session.execute(
        text(
            "UPDATE sources_registry SET reader_switched_by = CAST(:by AS TEXT), "
            "reader_switched_at = CASE WHEN CAST(:by AS TEXT) IS NULL THEN NULL ELSE now() END "
            "WHERE source_id = :s AND tenant_id = 'GLOBAL'"
        ),
        {"s": source_id, "by": reviewer},
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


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


async def upsert_source(
    session: AsyncSession, tenant_id: str, url: str, source_type: str, carrier_id: UUID | None
) -> tuple[UUID, bool]:
    """One source per (tenant, url without its fragment: migration 0029). Returns its id and whether
    this call created it."""
    found = await session.scalar(
        text(
            "SELECT source_id FROM sources_registry"
            " WHERE tenant_id = :t AND split_part(url, '#', 1) = split_part(:u, '#', 1)"
        ),
        {"t": tenant_id, "u": url},
    )
    if found is not None:
        return UUID(str(found)), False
    source_id = uuid7()
    await session.execute(
        text(
            "INSERT INTO sources_registry (source_id, tenant_id, url, source_type, carrier_id, status)"
            " VALUES (:i, :t, :u, :ty, :c, 'active')"
        ),
        {"i": source_id, "t": tenant_id, "u": url, "ty": source_type, "c": carrier_id},
    )
    return source_id, True


async def fetch_carrier_source_ids(
    session: AsyncSession, tenant_id: str, carrier_name: str, url_contains: str = ""
) -> list[UUID]:
    """A carrier's sources that still serve (not disabled), oldest first: what an operator names."""
    rows = await session.execute(
        text(
            "SELECT s.source_id FROM sources_registry s JOIN carriers k USING (carrier_id) "
            "WHERE s.tenant_id = :t AND k.name = :n AND s.status <> 'disabled' "
            "AND coalesce(s.url, '') LIKE '%' || :u || '%' ORDER BY s.source_id"
        ),
        {"t": tenant_id, "n": carrier_name, "u": url_contains},
    )
    return [r[0] for r in rows]


async def fetch_active_global_source_ids(session: AsyncSession) -> list[UUID]:
    """Every GLOBAL source whose status is `active`, oldest id first."""
    rows = await session.execute(
        text(
            "SELECT source_id FROM sources_registry "
            "WHERE tenant_id = 'GLOBAL' AND status = 'active' ORDER BY source_id"
        )
    )
    return [r[0] for r in rows]


async def fetch_reader_source_ids_not_at(
    session: AsyncSession, run_version: str, replies_version: str
) -> list[UUID]:
    """Active GLOBAL sources whose last ok run is NOT at `run_version` and whose latest document has
    at least one stored reader reply under `replies_version`: what an entries backfill can serve
    (ADR 0050 addendum). A source never read has no replies and is not listed."""
    rows = await session.execute(
        text(
            "SELECT s.source_id FROM sources_registry s "
            "JOIN LATERAL (SELECT r.reader_version FROM ingestion_runs r "
            "  WHERE r.source_id = s.source_id AND r.outcome = 'ok' "
            "  ORDER BY r.finished_at DESC, r.run_id DESC LIMIT 1) last ON true "
            "WHERE s.tenant_id = 'GLOBAL' AND s.status = 'active' "
            "AND last.reader_version IS DISTINCT FROM :run "
            "AND EXISTS (SELECT 1 FROM documents d JOIN reader_replies p ON p.raw_hash = d.raw_hash "
            "  WHERE d.source_id = s.source_id AND d.superseded_by IS NULL "
            "  AND p.reader_version = :rep) "
            "ORDER BY s.source_id"
        ),
        {"run": run_version, "rep": replies_version},
    )
    return [r[0] for r in rows]


async def fetch_source_urls(
    session: AsyncSession, tenant_id: str, ids: Sequence[UUID]
) -> dict[UUID, str]:
    """Each source's web address, to link a citation to its page. Only GLOBAL sources and the asking
    agency's own: a service session reads every row, so the filter is here. A source with no address
    has no entry."""
    rows = await session.execute(
        text(
            "SELECT source_id, url FROM sources_registry WHERE source_id = ANY(:ids) "
            "AND url IS NOT NULL AND tenant_id IN ('GLOBAL', :t)"
        ),
        {"ids": list(set(ids)), "t": tenant_id},
    )
    return {r[0]: r[1] for r in rows}
