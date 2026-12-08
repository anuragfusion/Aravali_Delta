"""SQL for re-enrich and enrich-retry (ADR 0044): the retry schedule, the version mark, and what a chunk's
enrichment wrote, in a form that compares equal to a re-enrichment that would write the same."""

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.repositories.appetite import appetite_params, stored_conditions
from core.db.repositories.ledger import FAILED, _enrichment_params
from core.models.ingest import IncomingChunk

_IDS = "CAST(:ids AS uuid[])"
_DUE = (
    f"{FAILED} AND enrich_given_up_at IS NULL "
    "AND COALESCE(next_enrich_at, first_seen_at + make_interval(secs => :base)) <= :now"
)


async def fetch_due_retries(
    session: AsyncSession, source_id: UUID, now: datetime, base_seconds: int, limit: int
) -> dict[UUID, int]:
    """chunk_id -> attempts so far, the longest-waiting first, at most `limit` (the per-run cap)."""
    rows = await session.execute(
        text(
            f"SELECT chunk_id, enrich_attempts FROM chunk_ledger WHERE source_id = :s AND {_DUE} "
            "ORDER BY COALESCE(next_enrich_at, first_seen_at), chunk_id LIMIT :limit"
        ),
        {"s": source_id, "now": now, "base": base_seconds, "limit": limit},
    )
    return {r[0]: r[1] for r in rows}


async def fetch_sources_due_retry(
    session: AsyncSession, now: datetime, base_seconds: int, limit: int
) -> list[UUID]:
    """Sources with a chunk due for retry, as many as one tick may start (the per-tick cap)."""
    rows = await session.execute(
        text(
            f"SELECT source_id FROM chunk_ledger WHERE {_DUE} GROUP BY source_id "
            "ORDER BY min(COALESCE(next_enrich_at, first_seen_at)), source_id LIMIT :limit"
        ),
        {"now": now, "base": base_seconds, "limit": limit},
    )
    return [r[0] for r in rows]


async def touch_enrich_attempt(
    session: AsyncSession,
    chunk_id: UUID,
    attempts: int,
    next_at: datetime | None,
    given_up_at: datetime | None,
) -> None:
    await session.execute(
        text(
            "UPDATE chunk_ledger SET enrich_attempts = :a, next_enrich_at = :n, "
            "enrich_given_up_at = :g WHERE chunk_id = :id"
        ),
        {"id": chunk_id, "a": attempts, "n": next_at, "g": given_up_at},
    )


async def touch_enrichment_version(
    session: AsyncSession, chunk_ids: Sequence[UUID], version: str
) -> None:
    """Re-enriched and found the same: the chunk is current, nothing it says changed."""
    await session.execute(
        text(f"UPDATE chunk_ledger SET enrichment_version = :v WHERE chunk_id = ANY({_IDS})"),
        {"ids": list(chunk_ids), "v": version},
    )


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    return v.isoformat() if isinstance(v, date) else str(v)


def _norm(v: Any) -> Any:
    """JSON-shaped, so a value read back from the database equals the one about to be written."""
    return json.loads(json.dumps(v, sort_keys=True, default=_plain))


def _parsed(params: dict[str, Any]) -> dict[str, Any]:
    """A write sends provenance as a JSON string; the database returns it as an object."""
    return params | {"prov": json.loads(params["prov"])}


_FORM = """
SELECT c.chunk_id, c.jurisdictions AS jur, c.jurisdiction_mode AS mode, c.page_start AS page,
  c.effective_date AS eff, c.effective_date_is_inferred AS eff_inf,
  c.jurisdiction_expression AS expr, c.jurisdiction_exclusions AS excl, c.mode_inherited AS inh,
  c.provenance AS prov, c.document_kind AS dk, c.conditionality AS cond,
  COALESCE((SELECT jsonb_agg(jsonb_build_object('lob', a.lob_code, 'label', a.class_label,
    'jur', a.jurisdiction_code, 'mode', a.jurisdiction_mode, 'res', a.scope_resolution,
    'excl', a.jurisdiction_exclusions, 'appetite', a.appetite, 'conf', a.confidence,
    'page', a.page_start, 'eff', a.effective_date, 'eff_inf', a.effective_date_is_inferred,
    'auth', a.authority_type, 'rank', a.authority_rank, 'prov', a.provenance))
    FROM appetite_rows a WHERE a.source_chunk_id = c.chunk_id), '[]'::jsonb) AS rows
FROM chunk_ledger c WHERE c.chunk_id = ANY(CAST(:ids AS uuid[]))
"""


def row_form(r: Mapping[str, Any]) -> Any:
    """An appetite row as its reader reads it (ADR 0044, "Compared as read"): raw JSON would count two
    spellings of one meaning as a change. The only one today: no `conditions` key is `[]`, read through
    `stored_conditions`. Another entry needs its own reason in the ADR, never "it was missing"."""
    n = _norm(r)
    prov = n.get("prov") or {}
    return n | {"prov": prov | {"conditions": stored_conditions(prov)}}


def _rows(rows: Sequence[Mapping[str, Any]]) -> list[Any]:
    return sorted((row_form(r) for r in rows), key=lambda r: json.dumps(r, sort_keys=True))


async def fetch_enrichment_forms(
    session: AsyncSession, chunk_ids: Sequence[UUID]
) -> dict[UUID, Any]:
    """What enrichment wrote for each chunk: its ledger fields and its appetite rows."""
    result = await session.execute(text(_FORM), {"ids": list(chunk_ids)})
    out: dict[UUID, Any] = {}
    for r in result:
        row = dict(r._mapping)
        chunk_id, rows = row.pop("chunk_id"), row.pop("rows")
        out[chunk_id] = _norm(row) | {"rows": _rows(rows)}
    return out


def enrichment_form(c: IncomingChunk, has_carrier: bool) -> Any:
    """The same form for a chunk about to be written (a row needs a carrier, as on insert)."""
    fields = _parsed(_enrichment_params(c)) | {
        "jur": list(c.jurisdictions),
        "mode": c.jurisdiction_mode,
    }
    rows = [_parsed(r) for r in appetite_params(c)] if has_carrier else []
    return _norm(fields) | {"rows": _rows(rows)}
