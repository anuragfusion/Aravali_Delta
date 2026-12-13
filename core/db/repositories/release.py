"""SQL for releasing a halted run (invariant 3). Service role writes the review; workers only read."""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7
from core.models.release import HaltedRun


async def fetch_halted_run(session: AsyncSession, run_id: UUID) -> HaltedRun | None:
    row = (
        await session.execute(
            text(
                "SELECT r.run_id, r.tenant_id, r.queue, r.source_id, r.source_object_key,"
                " r.parser_version, r.normaliser_version, r.proposed_diff, r.mode, r.enrichment_version,"
                " r.reader_version,"
                " (r.outcome = 'halted' AND r.mode <> 'release'"
                "  AND (r.review_decision IS NULL OR (r.review_decision = 'approved' AND EXISTS"
                "   (SELECT 1 FROM ingestion_runs f WHERE f.release_of = r.run_id"
                "    AND f.outcome IN ('error', 'halted'))))"
                "  AND r.proposed_diff IS NOT NULL AND r.proposed_diff <> '{}'::jsonb"
                "  AND (SELECT s.status FROM sources_registry s WHERE s.source_id = r.source_id)"
                "      = 'halted'"
                "  AND r.run_id = (SELECT l.run_id FROM ingestion_runs l"
                "   WHERE l.source_id = r.source_id AND l.outcome = 'halted' AND l.mode <> 'release'"
                "   AND l.proposed_diff IS NOT NULL ORDER BY l.created_at DESC, l.run_id DESC"
                "   LIMIT 1)) AS is_decidable"
                " FROM ingestion_runs r WHERE r.run_id = :r"
            ),
            {"r": run_id},
        )
    ).first()
    if row is None:
        return None
    return HaltedRun(
        row.run_id, row.tenant_id, row.queue, row.source_id, row.source_object_key,
        bool(row.is_decidable), row.parser_version, row.normaliser_version, row.proposed_diff or {},
        row.mode, row.enrichment_version, row.reader_version,
    )  # fmt: skip


async def touch_review(session: AsyncSession, run_id: UUID, actor: str, decision: str) -> bool:
    """Compare-and-set: True only for the one caller that decided it."""
    res = await session.execute(
        text(
            "UPDATE ingestion_runs SET review_decision = :d, reviewed_by = :a, reviewed_at = now()"
            " WHERE run_id = :r AND outcome = 'halted' AND mode <> 'release'"
            " AND (review_decision IS NULL OR (review_decision = 'approved' AND EXISTS"
            "  (SELECT 1 FROM ingestion_runs f WHERE f.release_of = :r"
            "   AND f.outcome IN ('error', 'halted'))))"
        ),
        {"d": decision, "a": actor, "r": run_id},
    )
    return int(res.rowcount) == 1  # type: ignore[attr-defined]


async def insert_release_run(session: AsyncSession, halted: HaltedRun, trace_id: UUID) -> UUID:
    run_id = uuid7()
    await session.execute(
        text(
            "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_id,"
            " source_object_key, outcome, mode, release_of, created_at)"
            " VALUES (:id, :t, :q, :tr, :s, :k, 'pending', 'release', :h, now())"
        ),
        {"id": run_id, "t": halted.tenant_id, "q": halted.queue, "tr": trace_id,
         "s": halted.source_id, "k": halted.object_key, "h": halted.run_id},
    )  # fmt: skip
    return run_id


async def touch_source_active(session: AsyncSession, source_id: UUID) -> None:
    """A reviewed halt is over: halted -> active. Any other status is left alone."""
    await session.execute(
        text(
            "UPDATE sources_registry SET status = 'active'"
            " WHERE source_id = :s AND status = 'halted'"
        ),
        {"s": source_id},
    )


async def insert_audit(
    session: AsyncSession, tenant_id: str, actor: str, action: str, detail: dict[str, object]
) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_log (audit_id, tenant_id, actor, action, store, detail, created_at)"
            " VALUES (:id, :t, :a, :act, NULL, CAST(:d AS jsonb), clock_timestamp())"
        ),
        {"id": uuid7(), "t": tenant_id, "a": actor, "act": action, "d": json.dumps(detail)},
    )


async def fetch_is_approved_release(session: AsyncSession, run_id: UUID, halted_id: UUID) -> bool:
    """True when `run_id` is the release run of `halted_id` and that halted run was approved."""
    row = (
        await session.execute(
            text(
                "SELECT 1 FROM ingestion_runs r JOIN ingestion_runs h ON h.run_id = r.release_of"
                " WHERE r.run_id = :r AND r.mode = 'release' AND r.release_of = :h"
                " AND h.outcome = 'halted' AND h.review_decision = 'approved'"
            ),
            {"r": run_id, "h": halted_id},
        )
    ).first()
    return row is not None


async def touch_revive_release(session: AsyncSession, halted_id: UUID) -> UUID | None:
    """The unique index allows one release run per halted run, so a failed one is reused."""
    row = (
        await session.execute(
            text(
                "UPDATE ingestion_runs SET outcome = 'pending', halt_reason = NULL,"
                " proposed_diff = NULL, finished_at = NULL"
                " WHERE release_of = :h AND outcome IN ('error', 'halted') RETURNING run_id"
            ),
            {"h": halted_id},
        )
    ).first()
    return None if row is None else UUID(str(row.run_id))


async def fetch_halted_baseline(session: AsyncSession, halted_id: UUID) -> HaltedRun | None:
    """What the reviewer saw (counts and versions), whether or not it is still decidable."""
    return await fetch_halted_run(session, halted_id)
