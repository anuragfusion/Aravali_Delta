"""The change feed, DERIVED from the ledger: no table of its own (ADR 0030, Phase G2c).

A chunk's `superseded_by` links the old chunk to the new one, and `appetite_rows` hang off
`source_chunk_id`. Two kinds of event, both raw values and never a resolved verdict:

  1. an appetite row of a chunk, with the row it replaced (same carrier, LOB, class and
     jurisdiction on the predecessor chunk) as `before`, or none for a brand-new row;
  2. a row of a RETIRED chunk that has no counterpart on the successor (or no successor): `after`
     is none.

Only live, confirmed rows count (invariant 19): a quarantined row, or a level-2 row no human
confirmed, never appears on either side. Which tenants' rows are visible is the session's business.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_OK = "{r}.state = 'live' AND ({r}.tenant_id = 'GLOBAL' OR {r}.source_confirmed)"
_SAME = (
    "{x}.carrier_id = {y}.carrier_id AND {x}.lob_code = {y}.lob_code "
    "AND {x}.class_label = {y}.class_label "
    "AND {x}.jurisdiction_code IS NOT DISTINCT FROM {y}.jurisdiction_code"
)
_COLS = (
    "{r}.appetite_row_id, {r}.tenant_id, {r}.carrier_id, {r}.lob_code, {r}.class_label, "
    "{r}.jurisdiction_code, {r}.jurisdiction_mode"
)

_CHANGED = (
    "SELECT " + _COLS.format(r="a") + ", b.appetite AS before_v, a.appetite AS after_v, "
    "n.chunk_id AS source_chunk_id, n.source_id, n.first_document_id AS document_id, "
    "n.page_start, n.first_seen_at AS changed_at "
    "FROM appetite_rows a JOIN chunk_ledger n ON n.chunk_id = a.source_chunk_id "
    "LEFT JOIN chunk_ledger o ON o.superseded_by = n.chunk_id AND o.state = 'retired' "
    "LEFT JOIN appetite_rows b ON b.source_chunk_id = o.chunk_id AND "
    + _SAME.format(x="b", y="a")
    + " AND "
    + _OK.format(r="b")
    + " WHERE "
    + _OK.format(r="a")
    + " AND b.appetite IS DISTINCT FROM a.appetite"
)
_GONE = (
    "SELECT " + _COLS.format(r="b") + ", b.appetite, NULL, "
    "o.chunk_id, o.source_id, o.first_document_id, o.page_start, o.retired_at "
    "FROM appetite_rows b JOIN chunk_ledger o ON o.chunk_id = b.source_chunk_id "
    "WHERE o.state = 'retired' AND o.retired_at IS NOT NULL AND "
    + _OK.format(r="b")
    + " AND NOT EXISTS (SELECT 1 FROM appetite_rows a WHERE a.source_chunk_id = o.superseded_by AND "
    + _SAME.format(x="a", y="b")
    + " AND "
    + _OK.format(r="a")
    + ")"
)


async def fetch_changes_page(  # noqa: PLR0913 - one filter per query parameter
    session: AsyncSession,
    *,
    since: datetime,
    carrier_ids: list[UUID] | None,
    tenant_id: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Changes strictly after `since`, oldest first by (changed_at, row id)."""
    where = ["changed_at > :since"]
    p: dict[str, Any] = {"since": since, "n": limit}
    if carrier_ids is not None:
        where.append("carrier_id = ANY(CAST(:cars AS uuid[]))")
        p["cars"] = carrier_ids
    if tenant_id is not None:
        where.append("tenant_id = :t")
        p["t"] = tenant_id
    if after is not None:
        where.append("(changed_at, appetite_row_id) > (:at, :ai)")
        p["at"], p["ai"] = after
    sql = (
        f"SELECT * FROM ({_CHANGED} UNION ALL {_GONE}) ch(appetite_row_id, tenant_id, carrier_id, "  # noqa: S608
        "lob_code, class_label, jurisdiction_code, jurisdiction_mode, before_v, after_v, source_chunk_id, source_id, "
        f"document_id, page_start, changed_at) WHERE {' AND '.join(where)} "
        "ORDER BY changed_at, appetite_row_id LIMIT :n"
    )
    return [dict(r._mapping) for r in await session.execute(text(sql), p)]
