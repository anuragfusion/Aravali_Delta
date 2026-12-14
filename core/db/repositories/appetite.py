"""appetite_rows: written with the chunk they came from, in the same transaction (ADR 0027).

A row follows its chunk: it has no retired state, so every read joins `chunk_ledger` on `live`.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.enrichment.appetite_rows import draft_scopes
from core.models.appetite import AppetiteDraft, Condition, Scope
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.ingest import AUTHORITY_RANK, IncomingChunk, NewChunk

# Queries are always as-of (docs/07). A date nobody stated is NULL and means "no limit", never "not
# valid" (invariant 17); both ends of the window count as valid.
# VERIFY: `valid_to` is read as the last valid day; no guide says which (docs/verify.md)
AS_OF = (
    "AND (a.valid_from IS NULL OR a.valid_from <= :as_of) "
    "AND (a.valid_to IS NULL OR a.valid_to >= :as_of) "
    "AND (a.effective_date IS NULL OR a.effective_date <= :as_of) "
)

_INSERT = text(
    """
    INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, class_label,
      jurisdiction_code, jurisdiction_mode, scope_resolution, jurisdiction_exclusions, appetite, source_chunk_id, confidence, page_start,
      effective_date, effective_date_is_inferred, authority_type, authority_rank, state,
      source_confirmed, provenance)
    VALUES (:id, :t, :carrier, :lob, :label, :jur, :mode, :res, CAST(:excl AS text[]), :appetite, :chunk, :conf, :page, :eff,
      :eff_inf, :auth, :rank, :state, false, CAST(:prov AS jsonb))
    """
)


def stored_conditions(prov: Mapping[str, Any] | None) -> list[Any]:
    """The ONE reader of `provenance.conditions` (ADR 0043, ADR 0044 "Compared as read"). A row
    written before conditions existed has no key, and that means none, the same as `[]`; those rows
    are never backfilled (the fence), so `prov["conditions"]` raises on them. Read it only here."""
    return list((prov or {}).get("conditions") or [])


def _stored(c: Condition) -> dict[str, str]:
    """A condition as stored: a `target_lob` that is None is not written, so a row's stored shape is
    what it was before unresolved notes existed (rows are compared as read, ADR 0044)."""
    return {k: v for k, v in asdict(c).items() if v is not None}


def stored_notes(prov: Mapping[str, Any] | None, key: str) -> list[Any]:
    """The reader of `provenance.disclaimers` and `provenance.unresolved_notes` (ADR 0046). A row
    written before them has no key, and that means none."""
    return list((prov or {}).get(key) or [])


def row_conditions(d: AppetiteDraft, sc: Scope) -> list[Condition]:
    """What `provenance.conditions` holds (ADR 0043). A footnote stays in `provenance.footnote`, where
    rows written before conditions existed have it; resolution reads it as a `note`."""
    out = [Condition("restriction", d.restriction)] if d.restriction else []
    out += [d.row_note] if d.row_note else []
    return out + ([Condition("partial_jurisdiction", sc.partial)] if sc.partial else [])


def appetite_params(c: IncomingChunk) -> list[dict[str, Any]]:
    """What a chunk's rows say, one per (draft, state), without the ids a write adds."""
    params: list[dict[str, Any]] = []
    for d in c.appetite:
        base: dict[str, Any] = {
            "raw_label": d.raw_label, "evidence": d.evidence, "footnote": d.footnote,
        }  # fmt: skip
        if d.printed_label:  # the class as printed; class_label is its core name
            base["label_raw"] = d.printed_label
        if d.disclaimers:
            base["disclaimers"] = list(d.disclaimers)
        if d.reader:  # a page-reader row says so (ADR 0052); a pattern row has no such key
            base |= dict(d.reader)
        scs, unapplied = draft_scopes(c, d)
        open_notes = [*d.unresolved, *([unapplied] if unapplied else [])]
        if open_notes:
            base["unresolved_notes"] = [_stored(x) for x in open_notes]
        for sc in scs:
            prov = base | {"conditions": [_stored(x) for x in row_conditions(d, sc)]}
            params.append(
                {
                    "lob": d.lob_code, "label": d.class_label, "jur": sc.code, "mode": sc.mode,
                    "res": sc.resolution, "excl": list(sc.excluded) or None,
                    "appetite": d.appetite, "conf": d.confidence, "page": d.page,
                    "eff": c.effective_date, "eff_inf": c.effective_date_is_inferred,
                    "auth": c.authority_type, "rank": AUTHORITY_RANK[c.authority_type],
                    "prov": json.dumps(prov, sort_keys=True),
                }
            )  # fmt: skip
    return params


async def insert_appetite_rows(session: AsyncSession, new: NewChunk, carrier_id: UUID) -> int:
    """One row per (draft, state). The row's state is its chunk's: a quarantined chunk's rows are
    quarantined, and nothing here confirms them (invariants 6, 19)."""
    params = [
        p | {"id": uuid7(), "t": new.tenant_id, "carrier": carrier_id, "chunk": new.chunk_id,
             "state": new.state}
        for p in appetite_params(new.chunk)
    ]  # fmt: skip
    if params:
        await session.execute(_INSERT, params)
    return len(params)


async def fetch_live_appetite(
    session: AsyncSession, carrier_id: UUID, lob_code: str | None = None, as_of: date | None = None
) -> list[dict[str, Any]]:
    """Live rows only: the chunk is live AND the row is not quarantined; valid on `as_of` (today)."""
    rows = await session.execute(
        text(
            "SELECT a.class_label, a.lob_code, a.appetite, a.jurisdiction_code, a.jurisdiction_mode, "
            "a.confidence, a.page_start, a.provenance, a.source_chunk_id "
            "FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE a.carrier_id = :car AND a.state = 'live' AND c.state = 'live' "
            + AS_OF
            + "AND (CAST(:lob AS text) IS NULL OR a.lob_code = :lob) ORDER BY a.class_label, a.lob_code"
        ),
        {"car": carrier_id, "lob": lob_code, "as_of": as_of or date.today()},
    )
    return [dict(r._mapping) for r in rows]


async def fetch_structured(
    session: AsyncSession,
    carrier_id: UUID,
    class_label: str,
    lob_code: str | None = None,
    as_of: date | None = None,
) -> list[dict[str, Any]]:
    """Live rows for one carrier and one class AS THE GUIDE PRINTS IT (case and spacing ignored,
    nothing fuzzy: class_code is NULL on every row until a crosswalk is verified). The state filter
    is applied by the caller, so a row naming no state can be reported rather than silently dropped.
    Row-level security already limits the rows to GLOBAL and the caller's own tenant."""
    rows = await session.execute(
        text(
            "SELECT a.tenant_id, a.class_label, a.lob_code, a.appetite, a.jurisdiction_code, "
            "a.confidence, a.page_start, a.source_chunk_id, a.authority_type, a.authority_rank, "
            "a.jurisdiction_mode, a.scope_resolution, a.jurisdiction_exclusions, "
            "c.last_seen_document_id AS document_id "
            "FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE a.carrier_id = :car AND a.state = 'live' AND c.state = 'live' "
            "AND lower(regexp_replace(btrim(a.class_label), '\\s+', ' ', 'g')) = :label "
            + AS_OF
            + "AND (CAST(:lob AS text) IS NULL OR a.lob_code = :lob) "
            "ORDER BY a.authority_rank DESC, a.jurisdiction_code NULLS LAST, a.lob_code"
        ),
        {
            "car": carrier_id,
            "label": " ".join(class_label.lower().split()),
            "lob": lob_code,
            "as_of": as_of or date.today(),
        },
    )
    return [dict(r._mapping) for r in rows]


async def fetch_rows_for_verdicts(
    session: AsyncSession, as_of: date | None = None
) -> list[dict[str, Any]]:
    """Every live GLOBAL row, one per (source, page, class, line, printed wording), the states it was
    written for collapsed into `states`: what the verdict test (ops/verdict_eval.py) scores. Read-only."""
    rows = await session.execute(
        text(
            "SELECT c.source_id, a.page_start, a.class_label, a.lob_code, a.appetite, "
            "a.provenance->>'raw_label' AS raw_label, a.provenance->>'label_raw' AS printed_label, "
            "a.provenance->>'evidence' AS evidence, "
            "array_remove(array_agg(DISTINCT a.jurisdiction_code), NULL) AS states "
            "FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE a.tenant_id = :t AND a.state = 'live' AND c.state = 'live' "
            + AS_OF
            + "GROUP BY c.source_id, a.page_start, a.class_label, a.lob_code, a.appetite, "
            "raw_label, printed_label, evidence "
            "ORDER BY c.source_id, a.page_start, a.class_label, a.lob_code"
        ),
        {"t": GLOBAL, "as_of": as_of or date.today()},
    )
    return [dict(r._mapping) for r in rows]


async def fetch_live_row_count(session: AsyncSession, source_id: UUID) -> int:
    """The appetite rows a source's live chunks carry. A row of a retired chunk is not counted:
    `appetite_rows.state` has no retired value, so every reader joins the live chunk (ADR 0029)."""
    return int(
        await session.scalar(
            text(
                "SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c "
                "ON c.chunk_id = a.source_chunk_id "
                "WHERE c.source_id = :s AND c.state = 'live' AND a.state = 'live'"
            ),
            {"s": source_id},
        )
        or 0
    )


async def fetch_live_source_rows(session: AsyncSession, source_id: UUID) -> list[dict[str, Any]]:
    """The live rows one source's live chunks carry, as fetch_live_row_count counts them (ADR 0057)."""
    rows = await session.execute(
        text(
            "SELECT a.class_label, a.lob_code, a.appetite, a.page_start FROM appetite_rows a "
            "JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE c.source_id = :s AND c.state = 'live' AND a.state = 'live' "
            "ORDER BY a.class_label, a.lob_code, a.page_start"
        ),
        {"s": source_id},
    )
    return [dict(r._mapping) for r in rows]


async def fetch_chunk_row_count(session: AsyncSession, chunk_ids: Sequence[UUID]) -> int:
    """The live appetite rows those chunks carry (what retiring them would take away)."""
    return int(
        await session.scalar(
            text(
                "SELECT count(*) FROM appetite_rows a JOIN chunk_ledger c "
                "ON c.chunk_id = a.source_chunk_id "
                "WHERE c.state = 'live' AND a.state = 'live' "
                "AND a.source_chunk_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": list(chunk_ids)},
        )
        or 0
    )
