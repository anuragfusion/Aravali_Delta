import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import RunResult
from core.models.runs import Queue, RunScope

_INSERT = text(
    """
    INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, outcome, created_at)
    VALUES (:run_id, :tenant_id, :queue, :trace_id, 'pending', now())
    """
)
# SECURITY DEFINER function (migration 0011): a worker must read its scope BEFORE it can set a
# tenant context, so this one lookup by run id bypasses the tenant policy and returns scope only.
_SCOPE = text("SELECT tenant_id, queue, trace_id FROM fetch_run_scope(:run_id)")
_OUTCOME = text(
    "UPDATE ingestion_runs SET outcome = :outcome, finished_at = now() WHERE run_id = :run_id"
)


async def insert_run(
    session: AsyncSession, *, run_id: UUID, tenant_id: str, queue: Queue, trace_id: UUID
) -> None:
    await session.execute(
        _INSERT,
        {"run_id": run_id, "tenant_id": tenant_id, "queue": queue.value, "trace_id": trace_id},
    )


async def fetch_run_scope(session: AsyncSession, run_id: UUID) -> RunScope | None:
    row = (await session.execute(_SCOPE, {"run_id": run_id})).first()
    if row is None:
        return None
    return RunScope(
        run_id=run_id, tenant_id=row.tenant_id, queue=Queue(row.queue), trace_id=row.trace_id
    )


async def touch_run_outcome(session: AsyncSession, run_id: UUID, outcome: str) -> None:
    await session.execute(_OUTCOME, {"run_id": run_id, "outcome": outcome})


async def touch_run_result(session: AsyncSession, res: RunResult) -> None:
    """Every run records its outcome, including the ones that did nothing."""
    result = await session.execute(
        text(
            "UPDATE ingestion_runs SET outcome = :o, source_id = :s, parser_version = :pv, "
            "normaliser_version = :nv, halt_reason = :hr, "
            "proposed_diff = CAST(:pd AS jsonb), finished_at = now() WHERE run_id = :r"
        ),
        {
            "r": res.run_id,
            "o": res.outcome,
            "s": res.source_id,
            "pv": res.versions.parser,
            "nv": res.versions.normaliser,
            "hr": res.halt_reason,
            "pd": None if res.proposed_diff is None else json.dumps(res.proposed_diff),
        },
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise LookupError(f"ingestion run {res.run_id} not found: every run must be recorded")
