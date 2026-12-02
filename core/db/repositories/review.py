"""The reviewer path's database side. Every transition goes through a SECURITY DEFINER function
(migration 0019); there is deliberately no UPDATE of the confirmation columns anywhere else."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.review import EdgeItem, ReviewItem

_QUEUE = text(
    """
    SELECT c.chunk_id, c.source_id, c.display_path, c.text, c.page_start,
           EXISTS (SELECT 1 FROM chunk_ledger l WHERE l.source_id = c.source_id
                   AND l.slot_key = c.slot_key AND l.state = 'live') AS would_supersede,
           c.first_seen_at
    FROM chunk_ledger c
    WHERE c.state = 'quarantined' AND c.quarantine_reason = 'awaiting_human_confirmation'
    ORDER BY c.first_seen_at, c.chunk_id LIMIT :n
    """
)
_EDGES = text(
    """
    SELECT e.edge_id, f.canonical_name, t.canonical_name, e.relation, e.confidence, e.source
    FROM concept_edges e JOIN concepts f ON f.concept_id = e.from_id
    JOIN concepts t ON t.concept_id = e.to_id
    WHERE e.status = 'proposed' ORDER BY e.relation, e.edge_id LIMIT :n
    """
)


async def fetch_review_queue(session: AsyncSession, limit: int = 100) -> list[ReviewItem]:
    """Row-level security scopes this to the caller's own tenant."""
    return [ReviewItem(*r) for r in await session.execute(_QUEUE, {"n": limit})]


async def fetch_edge_queue(session: AsyncSession, limit: int = 200) -> list[EdgeItem]:
    return [
        EdgeItem(r[0], r[1], r[2], r[3], float(r[4]), r[5])
        for r in await session.execute(_EDGES, {"n": limit})
    ]


async def _call(session: AsyncSession, fn: str, target: UUID, reviewer: str) -> str:
    row = await session.scalar(text(f"SELECT {fn}(:t, :r)"), {"t": target, "r": reviewer})
    return str(row)


async def touch_confirm_chunk(session: AsyncSession, chunk_id: UUID, reviewer: str) -> str:
    return await _call(session, "review_confirm_chunk", chunk_id, reviewer)


async def touch_reject_chunk(session: AsyncSession, chunk_id: UUID, reviewer: str) -> str:
    return await _call(session, "review_reject_chunk", chunk_id, reviewer)


async def touch_curate_edge(session: AsyncSession, edge_id: UUID, reviewer: str) -> str:
    return await _call(session, "review_curate_edge", edge_id, reviewer)


async def touch_reject_edge(session: AsyncSession, edge_id: UUID, reviewer: str) -> str:
    return await _call(session, "review_reject_edge", edge_id, reviewer)
