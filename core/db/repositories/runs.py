import json
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import RunResult, Versions
from core.models.runs import Queue, RunInput, RunScope

_INSERT = text(
    """
    INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_id, source_object_key,
      outcome, created_at, mode)
    VALUES (:run_id, :tenant_id, :queue, :trace_id, :source_id, :key, 'pending', now(), :mode)
    """
)
# SECURITY DEFINER function (migration 0011): a worker must read its scope BEFORE it can set a
# tenant context, so this one lookup by run id bypasses the tenant policy and returns scope only.
_SCOPE = text("SELECT tenant_id, queue, trace_id FROM fetch_run_scope(:run_id)")
_OUTCOME = text(
    "UPDATE ingestion_runs SET outcome = :outcome, finished_at = now() WHERE run_id = :run_id"
)


async def insert_run(  # noqa: PLR0913 - one row, every column required by name
    session: AsyncSession,
    *,
    run_id: UUID,
    tenant_id: str,
    queue: Queue,
    trace_id: UUID,
    source_object_key: str,
    source_id: UUID | None = None,
    mode: str = "normal",
) -> None:
    await session.execute(
        _INSERT,
        {
            "mode": mode,
            "run_id": run_id,
            "tenant_id": tenant_id,
            "queue": queue.value,
            "trace_id": trace_id,
            "source_id": source_id,
            "key": source_object_key,
        },
    )


async def fetch_run_input(session: AsyncSession, run_id: UUID) -> RunInput | None:
    """What a run says about its own input. Read under the run's scope, after the scope check."""
    row = (
        await session.execute(
            text(
                "SELECT r.source_id, r.source_object_key, r.mode, r.release_of, h.mode AS released"
                " FROM ingestion_runs r LEFT JOIN ingestion_runs h ON h.run_id = r.release_of"
                " WHERE r.run_id = :r"
            ),
            {"r": run_id},
        )
    ).first()
    return (
        None
        if row is None
        else RunInput(row.source_id, row.source_object_key, row.mode, row.release_of, row.released)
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
            "normaliser_version = :nv, halt_reason = :hr, enrichment_version = :ev, "
            "proposed_diff = CAST(:pd AS jsonb), chunks_inserted = :ci, chunks_retired = :cr, "
            "leftovers_superseded = :cl, reader_version = :rv, reader_counts = CAST(:rc AS jsonb), "
            "finished_at = now() WHERE run_id = :r"
        ),
        {
            "r": res.run_id,
            "o": res.outcome,
            "s": res.source_id,
            "pv": res.versions.parser,
            "nv": res.versions.normaliser,
            "hr": res.halt_reason,
            "ev": res.enrichment_version,
            "pd": None if res.proposed_diff is None else json.dumps(res.proposed_diff),
            "ci": res.counts[0],
            "cr": res.counts[1],
            "cl": res.counts[2],
            "rv": res.reader_version,
            "rc": None if res.reader_counts is None else json.dumps(dict(res.reader_counts)),
        },
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        raise LookupError(f"ingestion run {res.run_id} not found: every run must be recorded")


async def touch_run_error(session: AsyncSession, run_id: UUID, reason: str) -> None:
    """A run that could not be applied says why, as a reason CODE (never document text)."""
    await session.execute(
        text(
            "UPDATE ingestion_runs SET outcome = 'error', halt_reason = :r, finished_at = now() "
            "WHERE run_id = :id"
        ),
        {"id": run_id, "r": reason},
    )


async def fetch_open_run(session: AsyncSession, source_id: UUID) -> UUID | None:
    """The run still working on this source (pending, unfinished); errored runs do not count."""
    found = await session.scalar(
        text(
            "SELECT run_id FROM ingestion_runs WHERE source_id = :s AND outcome = 'pending' "
            "AND finished_at IS NULL LIMIT 1"
        ),
        {"s": source_id},
    )
    return None if found is None else UUID(str(found))


class LastWrite(NamedTuple):
    """The last run that WROTE chunks for a source: its bytes and the versions that read them."""

    object_key: str
    versions: Versions
    reader_version: str | None = None  # the page reader's (ADR 0052); None: it did not run


async def fetch_last_write(session: AsyncSession, source_id: UUID) -> LastWrite | None:
    """Only an `ok` run wrote chunks. A `noop` after a deploy records the new version while writing
    nothing, so it never counts as "already read under this version" (ADR 0040)."""
    row = (
        await session.execute(
            text(
                "SELECT source_object_key, parser_version, normaliser_version, reader_version "
                "FROM ingestion_runs "
                "WHERE source_id = :s AND outcome = 'ok' ORDER BY finished_at DESC, run_id DESC LIMIT 1"
            ),
            {"s": source_id},
        )
    ).first()
    return None if row is None else LastWrite(row[0], Versions(row[1], row[2]), row[3])


async def fetch_run_outcomes(
    session: AsyncSession, run_ids: list[UUID]
) -> dict[UUID, tuple[str, str | None]]:
    """Outcome and reason per run; `pending` means not finished."""
    rows = await session.execute(
        text("SELECT run_id, outcome, halt_reason FROM ingestion_runs WHERE run_id = ANY(:r)"),
        {"r": run_ids},
    )
    return {r[0]: (r[1], r[2]) for r in rows}


async def fetch_run_changes(
    session: AsyncSession, run_ids: list[UUID]
) -> dict[UUID, tuple[int, int, int] | None]:
    """Chunks each run inserted, retired (rows that were live) and swept (quarantined leftovers
    superseded), from the run's own record
    (migration 0032): what the batch runner stops on. None: not recorded, never read as 0."""
    rows = await session.execute(
        text(
            "SELECT run_id, chunks_inserted, chunks_retired, leftovers_superseded FROM ingestion_runs "
            "WHERE run_id = ANY(:r)"
        ),
        {"r": run_ids},
    )
    return {r[0]: None if r[1] is None else (r[1], r[2], r[3] or 0) for r in rows}
