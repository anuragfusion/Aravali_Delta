"""The cross-tenant ops view: one row per source, operational metadata only (owner ruling 2026-12-07).

Never selected: chunk or SOP text, document names, proposed diffs, and a tenant source's URL (an
upload's URL can carry the agency's document name). A GLOBAL source's URL is the public carrier page.
Problems first: halted, then a failing last run, degraded, an open run, disabled, ok. A disabled
source is disabled whatever its last run did. This view is
not an alert; nothing here tells anyone.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# problems first; `review`: a chunk whose enrichment kept failing, or whose table was unreadable, waits
# for a person (ADR 0044; unreadable_table added 2026-12-09)
# blocked, unsupported_format, parked: gaps in coverage, each counted apart (owner ruling 2026-12-08)
HEALTH = (
    "halted", "failing", "review", "no_rows", "rows_dropped", "degraded", "blocked", "pending",
    "unsupported_format", "parked", "no_document", "disabled", "ok",
)  # fmt: skip

_SQL = """
WITH last_run AS (
  SELECT DISTINCT ON (source_id) source_id, run_id, outcome, halt_reason, finished_at
  FROM ingestion_runs WHERE source_id IS NOT NULL ORDER BY source_id, created_at DESC, run_id DESC
), open_run AS (
  SELECT source_id, count(*) AS n, min(created_at) AS oldest FROM ingestion_runs
  WHERE outcome = 'pending' AND finished_at IS NULL AND source_id IS NOT NULL GROUP BY source_id
), counts AS (
  SELECT source_id, count(*) FILTER (WHERE state = 'live') AS live,
         count(*) FILTER (WHERE state = 'retired') AS retired,
         count(*) FILTER (WHERE state = 'quarantined') AS quarantined,
         -- a person looks: enrichment gave up (ADR 0044), or the table was unreadable, which no retry
         -- reads again and no other queue holds (owner 2026-12-09)
         count(*) FILTER (WHERE state = 'quarantined' AND (enrich_given_up_at IS NOT NULL
                          OR quarantine_reason LIKE 'unreadable_table%')) AS review
  FROM chunk_ledger GROUP BY source_id
), live_rows AS (
  SELECT c.source_id, count(*) AS n FROM appetite_rows a
  JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id
  WHERE c.state = 'live' AND a.state = 'live' GROUP BY c.source_id
), doc AS (  -- the latest document of a source and the one it superseded (ADR 0048)
  SELECT d.source_id, d.row_count AS now_rows, p.row_count AS prev_rows
  FROM documents d LEFT JOIN documents p ON p.superseded_by = d.document_id
  WHERE d.superseded_by IS NULL
), re_rows AS (  -- a re-enrich reads the same bytes: rows falling is our code, never the carrier
  SELECT DISTINCT ON (source_id) source_id,
         (proposed_diff->>'rows_before')::int AS before, (proposed_diff->>'rows_after')::int AS after
  FROM ingestion_runs WHERE mode = 're_enrich' AND outcome = 'ok' AND source_id IS NOT NULL
  ORDER BY source_id, created_at DESC, run_id DESC
), view AS (
  SELECT s.tenant_id, s.source_id, s.source_type, s.carrier_id,
         CASE WHEN s.tenant_id = 'GLOBAL' THEN s.url END AS url,
         s.status AS source_status, s.consecutive_failures, s.last_crawled_at, s.last_changed_at,
         CASE WHEN s.status = 'disabled' THEN 'disabled'  -- an operator's decision outranks any run
              WHEN s.status = 'halted' THEN 'halted' WHEN lr.outcome = 'error' THEN 'failing'
              WHEN c.review > 0 THEN 'review'
              -- a person parked it (not an appetite document, say): a decision, not work still to do
              WHEN s.status = 'parked' THEN 'parked'
              -- a GLOBAL source with a live document and no rows, and nobody said it is prose: the
              -- first-day case a delta alarm cannot see. A person's declaration is the one way out.
              WHEN s.tenant_id = 'GLOBAL' AND dc.source_id IS NOT NULL AND coalesce(lr2.n, 0) = 0
                   AND s.expected_shape IS NULL THEN 'no_rows'
              -- NULL is never zero (invariant 17): a document with no recorded count is not compared
              WHEN s.tenant_id = 'GLOBAL' AND dc.prev_rows > 0
                   AND dc.now_rows < dc.prev_rows * CAST(:ratio AS float) THEN 'rows_dropped'
              WHEN s.tenant_id = 'GLOBAL' AND rr.before > 0
                   AND rr.after < rr.before * CAST(:ratio AS float) THEN 'rows_dropped'
              WHEN s.status = 'degraded' THEN 'degraded'
              WHEN s.status = 'blocked' THEN 'blocked' WHEN o.n > 0 THEN 'pending'
              -- an html source we cannot read yet; one that has a document is read like any other
              WHEN s.expected_format = 'html' AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.source_id = s.source_id)
                   THEN 'unsupported_format'
              -- registered from the source list, active, and no document ever came of it: it looks fine
              WHEN s.tenant_id = 'GLOBAL' AND s.expected_format IS NOT NULL
                   AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.source_id = s.source_id)
                   THEN 'no_document'
              ELSE 'ok' END AS health,
         coalesce(c.live, 0) AS live_chunks, coalesce(c.retired, 0) AS retired_chunks,
         coalesce(c.quarantined, 0) AS quarantined_chunks, coalesce(c.review, 0) AS review_chunks,
         coalesce(o.n, 0) AS open_runs, o.oldest AS oldest_open_run_at,
         lr.run_id AS last_run_id, lr.outcome AS last_run_outcome,
         lr.halt_reason AS last_halt_reason, lr.finished_at AS last_run_finished_at
  FROM sources_registry s
  LEFT JOIN last_run lr ON lr.source_id = s.source_id
  LEFT JOIN open_run o ON o.source_id = s.source_id
  LEFT JOIN counts c ON c.source_id = s.source_id
  LEFT JOIN live_rows lr2 ON lr2.source_id = s.source_id
  LEFT JOIN doc dc ON dc.source_id = s.source_id
  LEFT JOIN re_rows rr ON rr.source_id = s.source_id
)
SELECT * FROM view WHERE CAST(:health AS text) IS NULL OR health = :health
ORDER BY array_position(CAST(:order AS text[]), health), tenant_id, source_id
LIMIT :limit OFFSET :offset
"""


_CONFLICTS = """
SELECT a.carrier_id, min(a.class_label) AS class_label, a.lob_code, a.jurisdiction_code,
       array_agg(DISTINCT a.appetite ORDER BY a.appetite) AS appetites, count(*) AS statements
FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id
WHERE a.state = 'live' AND c.state = 'live' AND a.jurisdiction_code IS NOT NULL
GROUP BY a.tenant_id, a.authority_type, a.carrier_id, a.program_id,
         lower(regexp_replace(btrim(a.class_label), '\\s+', ' ', 'g')), a.lob_code, a.jurisdiction_code
HAVING count(DISTINCT a.appetite) > 1
ORDER BY a.carrier_id, 2, a.lob_code, a.jurisdiction_code LIMIT :limit
"""


async def fetch_appetite_conflicts(session: AsyncSession, limit: int = 200) -> list[dict[str, Any]]:
    """One (class, line, state) of one carrier and one authority that two live statements answer
    differently. Level 2 against level 3 is not one: they differ by design, and are not grouped.
    Expected 0 (owner 2026-12-09): the day it is not, it is known at once, not from a producer."""
    rows = await session.execute(text(_CONFLICTS), {"limit": limit})
    return [dict(r._mapping) for r in rows]


async def fetch_ops_rows(
    session: AsyncSession, health: str | None, limit: int, offset: int, rows_fell_ratio: float
) -> list[dict[str, Any]]:
    """Service role only (it reads every tenant). ponytail: offset paging; a cursor if ops ever pages
    past a few thousand sources."""
    rows = await session.execute(
        text(_SQL),
        {
            "health": health,
            "order": list(HEALTH),
            "limit": limit,
            "offset": offset,
            "ratio": rows_fell_ratio,
        },
    )
    return [dict(r._mapping) for r in rows]


async def fetch_prose_declared_count(session: AsyncSession) -> int:
    """Sources a person declared prose. Every escape hatch is counted (ADR 0048): the number rising is
    a signal in itself, because 0 rows -> alarm -> "mark it prose" -> alarm gone is how a hatch becomes a cure."""
    return int(
        await session.scalar(
            text(
                "SELECT count(*) FROM sources_registry WHERE expected_shape = 'prose' AND status <> 'disabled'"
            )
        )
        or 0
    )


_SHAPES = """
SELECT count(*) FILTER (WHERE jsonb_path_exists(shapes, '$[*] ? (@.shape == "none")')) AS shapes_none,
       count(*) FILTER (WHERE shapes IS NULL) AS shapes_unrecorded
FROM documents WHERE tenant_id = 'GLOBAL' AND superseded_by IS NULL
"""


async def fetch_retry_orphans(session: AsyncSession) -> int:
    """Enrichment-failed chunks the retry will never take: their source is disabled or halted, and the
    cron skips those (65 on 2026-12-09, all on disabled duplicates). A chunk waiting for a retry that
    cannot come is a gap that looks like work in progress."""
    return int(
        await session.scalar(
            text(
                "SELECT count(*) FROM chunk_ledger c JOIN sources_registry s USING (source_id) "
                "WHERE c.state = 'quarantined' AND c.quarantine_reason LIKE 'enrichment\\_%' "
                "AND c.enrich_given_up_at IS NULL AND s.status IN ('disabled', 'halted')"
            )
        )
        or 0
    )


async def fetch_parked_chunks(session: AsyncSession) -> int:
    """Live chunks moved off their slot to make room for a moved one (ADR 0049): absent from the
    reading, so spaced crawls retire them, or a later reading hands them a slot back. Neither is a leak."""
    return int(
        await session.scalar(
            text(
                "SELECT count(*) FROM chunk_ledger WHERE state = 'live' AND slot_key LIKE '%#parked:%'"
            )
        )
        or 0
    )


async def fetch_unmatched_acronym_rows(session: AsyncSession) -> int:
    """Matrix rows (live chunks, one per printed row) whose row note carries an acronym that is a column
    header's initials and matched nothing (ADR 0046 addendum, measurement only): a note is counted
    once, not once per line it sits on. Falls to 0 when confirmed mappings arrive."""
    return int(
        await session.scalar(
            text(
                "SELECT count(DISTINCT c.chunk_id) FROM appetite_rows a "
                "JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
                "WHERE a.state = 'live' AND c.state = 'live' AND a.provenance->'unresolved_notes' "
                '@> \'[{"kind": "row_note_unmatched_acronym"}]\'::jsonb'
            )
        )
        or 0
    )


_READER = """
WITH last_ok AS (  -- the run that wrote what each source serves now
  SELECT DISTINCT ON (source_id) source_id, reader_counts FROM ingestion_runs
  WHERE outcome = 'ok' AND source_id IS NOT NULL ORDER BY source_id, finished_at DESC, run_id DESC
)
SELECT count(*) FILTER (WHERE (reader_counts->>'pages_unread')::int > 0) AS pages_unread,
       coalesce(sum((reader_counts->>'rows_no_code')::int), 0) AS rows_no_code,
       coalesce(sum((reader_counts->>'grid_unknown')::int), 0) AS grid_unknown,
       coalesce(sum((reader_counts->>'grid_unknown_unmeasurable_mark')::int), 0) AS grid_unmeasurable,
       coalesce(sum((reader_counts->>'grid_near_miss')::int), 0) AS grid_near_miss,
       coalesce(sum((reader_counts->>'grid_unknown_key_looks_incomplete')::int), 0)
         AS grid_key_incomplete,
       (SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id
        WHERE a.state = 'live' AND c.state = 'live' AND a.provenance->>'extractor' = 'reader') AS rows
FROM last_ok WHERE reader_counts IS NOT NULL
"""


async def fetch_reader_signals(session: AsyncSession) -> dict[str, int]:
    """The page reader in ingest (ADR 0052), from each source's last `ok` run: runs whose reader left a
    page unread, verified rows it could not write (no confirmed code), and the live rows it wrote. The
    grid step's (ADR 0055 B6, rulings 3 and 4): cells in a grid left unknown, of them the unmeasurable
    marks, and matches near the ink band's edge; and (B8) hits made unknown because the key looks to
    miss a wording. A run from before B6 (or B8) has no such key: it adds 0."""
    r = (await session.execute(text(_READER))).one()
    return {
        "reader_pages_unread": int(r.pages_unread),
        "reader_rows": int(r.rows),
        "reader_rows_no_code": int(r.rows_no_code),
        "reader_grid_unknown": int(r.grid_unknown),
        "reader_grid_unmeasurable": int(r.grid_unmeasurable),
        "reader_grid_near_miss": int(r.grid_near_miss),
        "reader_grid_key_incomplete": int(r.grid_key_incomplete),
    }


_EMPTY_PAGES = """
WITH ver AS (  -- the newest reader version stored for these bytes: an older reader's reply is history
  SELECT DISTINCT ON (raw_hash) raw_hash, reader_version FROM reader_replies
  WHERE reader <> 'tables'  -- the tables half has its own version (ADR 0058 D4)
  ORDER BY raw_hash, created_at DESC, reader_version
), empty AS (
  SELECT d.source_id, d.document_id, r.page FROM documents d
  JOIN ver v ON v.raw_hash = d.raw_hash
  JOIN reader_replies r ON r.raw_hash = v.raw_hash AND r.reader_version = v.reader_version
  WHERE d.tenant_id = 'GLOBAL' AND d.superseded_by IS NULL AND r.reader = 'sections'
    AND jsonb_typeof(r.reply->'reading'->'sections') = 'array'
    AND jsonb_array_length(r.reply->'reading'->'sections') = 0
)
SELECT e.source_id, e.page, count(*) AS rows FROM empty e
JOIN chunk_ledger c ON c.last_seen_document_id = e.document_id AND c.page_start = e.page
  AND c.tenant_id = 'GLOBAL' AND c.state = 'live'
JOIN appetite_rows a ON a.source_chunk_id = c.chunk_id AND a.tenant_id = c.tenant_id
  AND a.state = 'live' AND a.provenance->>'extractor' IS DISTINCT FROM 'reader'
GROUP BY e.source_id, e.page ORDER BY e.source_id, e.page
"""


@dataclass(frozen=True)
class EmptyPage:
    source_id: UUID
    page: int
    rows: int  # live pattern rows on that page


async def fetch_reader_empty_pages(session: AsyncSession) -> list[EmptyPage]:
    """Pages of current GLOBAL documents whose stored sections reply is empty while live pattern rows
    sit on that page (owner 2026-12-14: 6 of 177 empty replies looked like misses). For a person to
    review and maybe re-read (ops.reread_pages); never an input to the reader."""
    rows = await session.execute(text(_EMPTY_PAGES))
    return [EmptyPage(r.source_id, int(r.page), int(r.rows)) for r in rows]


async def fetch_batch_signals(session: AsyncSession, rows_fell_ratio: float) -> dict[str, int]:
    """What is printed after every ingest batch (owner ruling 2026-12-09). `no_rows` and `rows_dropped`
    count each source once, under the health that outranks them (a halted source is `halted`).
    ponytail: reads the whole ops view; a count query of its own if sources pass a few thousand."""
    health = [r["health"] for r in await fetch_ops_rows(session, None, 100000, 0, rows_fell_ratio)]
    shapes = (await session.execute(text(_SHAPES))).one()
    quarantined = await session.scalar(
        text("SELECT count(*) FROM chunk_ledger WHERE state = 'quarantined'")
    )
    return {
        "no_rows": health.count("no_rows"),
        "rows_dropped": health.count("rows_dropped"),
        "shapes_none": int(shapes.shapes_none),
        "shapes_unrecorded": int(shapes.shapes_unrecorded),
        "quarantined": int(quarantined or 0),
        "retry_orphans": await fetch_retry_orphans(session),
        "prose_declared": await fetch_prose_declared_count(session),
        "parked_chunks": await fetch_parked_chunks(session),
        "row_note_unmatched_acronym": await fetch_unmatched_acronym_rows(session),
        "reader_empty_with_pattern_rows": len(await fetch_reader_empty_pages(session)),
    } | await fetch_reader_signals(session)
