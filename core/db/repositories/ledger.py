"""chunk_ledger writes for the delta engine. Nothing here deletes: retire and supersede only."""

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ingest import (
    AUTHORITY_RANK,
    AbsenceDecision,
    IncomingChunk,
    LiveChunk,
    NewChunk,
)

_IDS = "CAST(:ids AS uuid[])"


_ROW = (
    "SELECT chunk_id, lineage_id, chunk_hash, slot_key, revision, pending_retire_count, "
    "first_absent_at, absent_parser_version, absent_normaliser_version FROM chunk_ledger "
)
FAILED = "state = 'quarantined' AND quarantine_reason LIKE 'enrichment\\_%'"


async def fetch_live_chunks(session: AsyncSession, source_id: UUID) -> list[LiveChunk]:
    rows = await session.execute(
        text(_ROW + "WHERE source_id = :s AND state = 'live' ORDER BY slot_key"), {"s": source_id}
    )
    return [LiveChunk(*r) for r in rows]


async def fetch_failed_enrichments(session: AsyncSession, source_id: UUID) -> list[LiveChunk]:
    """Every chunk quarantined because enrichment failed, due or not, given up or not (ADR 0044)."""
    rows = await session.execute(
        text(_ROW + f"WHERE source_id = :s AND {FAILED} ORDER BY slot_key, revision"),
        {"s": source_id},
    )
    return [LiveChunk(*r) for r in rows]


async def fetch_quarantined_hashes(session: AsyncSession, source_id: UUID) -> set[str]:
    """So a quarantined chunk that keeps arriving is not inserted again on every crawl. A chunk
    quarantined because ENRICHMENT failed is not in this set: the next crawl must try it again."""
    rows = await session.execute(
        text(
            "SELECT chunk_hash FROM chunk_ledger WHERE source_id = :s AND state = 'quarantined' "
            "AND quarantine_reason NOT LIKE 'enrichment\\_%'"
        ),
        {"s": source_id},
    )
    return {r[0] for r in rows}


def _enrichment_params(c: IncomingChunk) -> dict[str, Any]:
    return {
        "page": c.page_start,
        "eff": c.effective_date,
        "eff_inf": c.effective_date_is_inferred,
        "expr": c.jurisdiction_expression,
        "excl": list(c.jurisdiction_exclusions) or None,
        "inh": c.mode_inherited,
        "prov": json.dumps(c.provenance, sort_keys=True, default=str),
        "dk": c.document_kind,
        "cond": c.conditionality,
    }


async def insert_chunk(session: AsyncSession, new: NewChunk) -> None:
    c = new.chunk
    await session.execute(
        text(
            """
            INSERT INTO chunk_ledger (chunk_id, tenant_id, lineage_id, source_id,
              first_document_id, last_seen_document_id, chunk_hash, stable_path, display_path,
              ordinal, slot_key, text, token_count, chunk_kind, jurisdictions, jurisdiction_mode,
              authority_type, authority_rank, state, quarantine_reason, parser_version,
              normaliser_version, revision, first_seen_at, last_seen_at, page_start, effective_date,
              effective_date_is_inferred, jurisdiction_expression, jurisdiction_exclusions,
              mode_inherited, provenance, document_kind, conditionality, enrichment_version)
            VALUES (:id, :t, :lin, :s, :d, :d, :h, :sp, :dp, :o, :slot, :txt, :tok, :kind,
              CAST(:jur AS text[]), :mode, :auth, :rank, :state, :reason, :pv, :nv, :rev, :n, :n, :page,
              :eff, :eff_inf, :expr, CAST(:excl AS text[]), :inh, CAST(:prov AS jsonb), :dk, :cond, :ev)
            """
        ),
        {
            "id": new.chunk_id,
            "t": new.tenant_id,
            "lin": new.lineage_id,
            "s": new.source_id,
            "d": new.document_id,
            "h": c.chunk_hash,
            "sp": c.stable_path,
            "dp": c.display_path,
            "o": c.ordinal,
            "slot": c.slot_key,
            "txt": c.text,
            "tok": c.token_count,
            "kind": c.chunk_kind,
            "jur": list(c.jurisdictions),
            "mode": c.jurisdiction_mode,
            "auth": c.authority_type,
            "rank": AUTHORITY_RANK[c.authority_type],
            "state": new.state,
            "reason": new.reason,
            "pv": new.versions.parser,
            "nv": new.versions.normaliser,
            "rev": new.revision,
            "n": new.now,
            "ev": new.enrichment_version,
        }
        | _enrichment_params(c),
    )


async def touch_seen(
    session: AsyncSession, chunk_ids: list[UUID], document_id: UUID, now: datetime
) -> None:
    """Seen again: move last_seen forward and clear any absence or staleness. The text, hash and
    document_id never change (invariant 5)."""
    await session.execute(
        text(
            "UPDATE chunk_ledger SET last_seen_document_id = :d, last_seen_at = :n, "
            "pending_retire_count = 0, first_absent_at = NULL, absent_parser_version = NULL, "
            f"absent_normaliser_version = NULL, is_stale = false WHERE chunk_id = ANY({_IDS})"
        ),
        {"ids": chunk_ids, "d": document_id, "n": now},
    )


async def touch_absence(session: AsyncSession, chunk_id: UUID, decision: AbsenceDecision) -> None:
    await session.execute(
        text(
            "UPDATE chunk_ledger SET pending_retire_count = :c, first_absent_at = :f, "
            "absent_parser_version = :p, absent_normaliser_version = :v WHERE chunk_id = :id"
        ),
        {
            "id": chunk_id,
            "c": decision.pending_retire_count,
            "f": decision.first_absent_at,
            "p": decision.parser_version,
            "v": decision.normaliser_version,
        },
    )


async def touch_move_slots(
    session: AsyncSession, source_id: UUID, moves: list[tuple[UUID, str]]
) -> None:
    """Live chunks the reading puts at another slot take that slot in place: text, hash, id, lineage
    and vector stay (ADR 0049). Two steps, so no slot ever holds two live rows (swaps, shifts): every
    mover, and any other live row still on a slot a mover goes to (a chunk this reading no longer
    makes, whose absence is only recorded), first steps to a parked slot no reading makes; then the
    movers take their slots. A parked chunk stays live until spaced crawls retire it (invariant 3)."""
    if not moves:
        return
    ids, slots = [m[0] for m in moves], [m[1] for m in moves]
    await session.execute(
        text(
            "UPDATE chunk_ledger SET slot_key = slot_key || '#parked:' || chunk_id::text "
            f"WHERE source_id = :s AND state = 'live' AND (chunk_id = ANY({_IDS}) "
            "OR slot_key = ANY(:k))"
        ),
        {"s": source_id, "ids": ids, "k": slots},
    )
    await session.execute(
        text(
            "UPDATE chunk_ledger c SET slot_key = m.slot "
            f"FROM unnest({_IDS}, CAST(:k AS text[])) AS m(id, slot) WHERE c.chunk_id = m.id"
        ),
        {"ids": ids, "k": slots},
    )


async def touch_stale(session: AsyncSession, chunk_ids: list[UUID]) -> None:
    """A quarantined replacement exists: the predecessor stays LIVE and is flagged, not retired."""
    await session.execute(
        text(f"UPDATE chunk_ledger SET is_stale = true WHERE chunk_id = ANY({_IDS})"),
        {"ids": chunk_ids},
    )


async def touch_retire(
    session: AsyncSession, chunk_id: UUID, now: datetime, superseded_by: UUID | None = None
) -> None:
    await session.execute(
        text(
            "UPDATE chunk_ledger SET state = 'retired', retired_at = :n, "
            "superseded_by = COALESCE(:sup, superseded_by) WHERE chunk_id = :id"
        ),
        {"id": chunk_id, "n": now, "sup": superseded_by},
    )


async def touch_retire_quarantined_leftovers(
    session: AsyncSession, source_id: UUID, hashes: list[str], now: datetime
) -> int:
    """A quarantined row this reading does not make, at a slot whose live chunk this reading does
    make, is superseded by that live chunk: no retry can take it up (its text is in no reading), and
    left alone it only inflates the quarantined count. Nothing live or indexed is touched; the row is
    retired with its successor named when that chunk is of the same lineage, never deleted (ADR 0044).
    Returns how many."""
    result = await session.execute(
        text(
            "UPDATE chunk_ledger q SET state = 'retired', retired_at = :n, "
            "superseded_by = CASE WHEN l.lineage_id = q.lineage_id THEN l.chunk_id END "
            "FROM chunk_ledger l WHERE q.source_id = :s AND q.state = 'quarantined' "
            "AND l.source_id = :s AND l.state = 'live' AND l.slot_key = q.slot_key "
            "AND l.chunk_hash = ANY(:h) AND NOT (q.chunk_hash = ANY(:h))"
        ),
        {"s": source_id, "h": hashes, "n": now},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def touch_retire_quarantined_orphans(
    session: AsyncSession, source_id: UUID, hashes: list[str], slots: list[str], now: datetime
) -> int:
    """A quarantined row whose text AND slot this reading does not make is retired with no successor
    (owner, 2026-12-10, ADR 0044 addendum): nothing will ever take its slot, no retry can take it up,
    and it was never live or indexed. An empty reading is no evidence of anything: it retires nothing.
    Retired, never deleted. Returns how many."""
    if not hashes:
        return 0
    result = await session.execute(
        text(
            "UPDATE chunk_ledger SET state = 'retired', retired_at = :n WHERE source_id = :s "
            "AND state = 'quarantined' AND NOT (chunk_hash = ANY(:h)) AND NOT (slot_key = ANY(:k))"
        ),
        {"s": source_id, "h": hashes, "k": slots, "n": now},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def touch_link_successor(session: AsyncSession, old: UUID, new: UUID) -> None:
    await session.execute(
        text("UPDATE chunk_ledger SET superseded_by = :n WHERE chunk_id = :o"), {"o": old, "n": new}
    )


async def touch_corpus_epoch(session: AsyncSession, scope_key: str, tenant_id: str) -> int:
    """Bump the scope's epoch and return the new value (vectors written this run carry it)."""
    epoch = await session.scalar(
        text(
            "INSERT INTO corpus_epochs (scope_key, tenant_id, epoch) VALUES (:k, :t, 1) "
            "ON CONFLICT (scope_key) DO UPDATE SET epoch = corpus_epochs.epoch + 1 RETURNING epoch"
        ),
        {"k": scope_key, "t": tenant_id},
    )
    return int(epoch)


async def touch_retire_failed_attempts(session: AsyncSession, new: NewChunk) -> None:
    """A new attempt at the same chunk replaces earlier attempts that failed to enrich. Only
    quarantined rows are touched, so nothing that was ever live or indexed changes."""
    await session.execute(
        text(
            "UPDATE chunk_ledger SET state = 'retired', retired_at = :n, superseded_by = :new "
            "WHERE source_id = :s AND slot_key = :slot AND chunk_hash = :h AND chunk_id <> :new "
            "AND state = 'quarantined' AND quarantine_reason LIKE 'enrichment\\_%'"
        ),
        {
            "s": new.source_id,
            "slot": new.chunk.slot_key,
            "h": new.chunk.chunk_hash,
            "new": new.chunk_id,
            "n": new.now,
        },
    )
