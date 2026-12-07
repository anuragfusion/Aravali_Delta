"""Reads of ingestion_runs for the jobs endpoints (service role) and chunk previews for the
re-derived diff. Read-only."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_COLS = (
    "run_id, tenant_id, source_id, queue, outcome, halt_reason, proposed_diff, parser_version, "
    "created_at, finished_at, reviewed_by, review_decision"
)


async def fetch_run(session: AsyncSession, run_id: UUID) -> dict[str, Any] | None:
    """The run row, including the object key (callers must not serialise it)."""
    row = (
        await session.execute(
            text(f"SELECT {_COLS}, source_object_key FROM ingestion_runs WHERE run_id = :r"),  # noqa: S608
            {"r": run_id},
        )
    ).first()
    return None if row is None else dict(row._mapping)


async def fetch_runs_page(
    session: AsyncSession,
    source_id: UUID | None,
    outcome: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Oldest first by (created_at, run_id); `limit` is the caller's page size plus one."""
    where: list[str] = ["true"]
    p: dict[str, Any] = {"n": limit}
    if source_id is not None:
        where.append("source_id = :s")
        p["s"] = source_id
    if outcome is not None:
        where.append("outcome = :o")
        p["o"] = outcome
    if after is not None:
        where.append("(created_at, run_id) > (:at, :ai)")
        p["at"], p["ai"] = after
    sql = f"SELECT {_COLS} FROM ingestion_runs WHERE {' AND '.join(where)} ORDER BY created_at, run_id LIMIT :n"  # noqa: S608
    return [dict(r._mapping) for r in await session.execute(text(sql), p)]


async def fetch_chunk_refs(
    session: AsyncSession, chunk_ids: list[UUID], preview: int
) -> dict[UUID, tuple[str, str, str]]:
    rows = await session.execute(
        text(
            "SELECT chunk_id, stable_path, display_path, left(text, :p) FROM chunk_ledger "
            "WHERE chunk_id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": chunk_ids, "p": preview},
    )
    return {r[0]: (r[1], r[2], r[3]) for r in rows}
