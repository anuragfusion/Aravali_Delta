"""The confirm queue (ADR 0054): every UNCONFIRMED entry on the latest live document of each GLOBAL
source. Read only; a confirmation still goes through the definer functions in `legend.py`."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.legend import QueueEntry

# `waiting` is per DOCUMENT, not per wording: the reader rows on it that are not yet usable, i.e. the
# latest reader run's rows_no_code plus the live reader rows whose level is unknown. A sort key for the
# person, never a statement that confirming one wording unlocks that many.
_QUEUE = text(
    """
    WITH latest AS (
      SELECT DISTINCT ON (d.source_id) d.document_id, d.source_id
      FROM documents d WHERE d.tenant_id = 'GLOBAL' AND d.superseded_by IS NULL
      ORDER BY d.source_id, d.revision DESC
    ), waiting AS (
      SELECT l.source_id,
        COALESCE((SELECT (r.reader_counts ->> 'rows_no_code')::int FROM ingestion_runs r
                  WHERE r.source_id = l.source_id AND r.outcome = 'ok' AND r.reader_counts IS NOT NULL
                  ORDER BY r.finished_at DESC NULLS LAST LIMIT 1), 0)
        + (SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id
           WHERE c.source_id = l.source_id AND c.state = 'live' AND a.appetite = 'unknown'
             AND a.provenance ->> 'extractor' = 'reader') AS n
      FROM latest l
    )
    SELECT e.entry_id, e.document_id, e.kind, e.wording, e.evidence, e.page, k.name, s.url, w.n
    FROM document_legend_entries e
    JOIN latest l ON l.document_id = e.document_id
    JOIN sources_registry s ON s.source_id = l.source_id
    LEFT JOIN carriers k ON k.carrier_id = s.carrier_id
    JOIN waiting w ON w.source_id = l.source_id
    WHERE e.confirmed_by IS NULL AND (CAST(:kind AS text) IS NULL OR e.kind = :kind)
    ORDER BY e.kind, e.wording, e.document_id, e.page
    """
)


async def fetch_confirm_queue(session: AsyncSession, kind: str | None = None) -> list[QueueEntry]:
    """Unconfirmed only: a confirmed entry is never offered again, so never changed by a group."""
    return [QueueEntry(*r) for r in await session.execute(_QUEUE, {"kind": kind})]
