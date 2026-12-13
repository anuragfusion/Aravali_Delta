"""Legend entries (ADR 0050). GLOBAL only. A level is set by one SECURITY DEFINER function, once,
by an allowlisted human; nothing here can write it any other way."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.enrichment.legend_candidates import LegendCandidate
from core.models.ids import uuid7
from core.models.legend import StoredLegendEntry

LEVELS = ("target", "acceptable", "restricted", "declined", "not_applicable", "unknown")
_INSERT = text(
    """
    INSERT INTO document_legend_entries (entry_id, document_id, tenant_id, page, kind, mark,
      mark_is_hint, wording, evidence)
    VALUES (:id, :doc, 'GLOBAL', :page, :kind, :mark, :hint, :wording, :evidence)
    ON CONFLICT DO NOTHING
    """
)
_FETCH = text(
    """
    SELECT entry_id, document_id, page, kind, mark, mark_is_hint, wording, evidence,
           level, confirmed_by, confirmed_at, code
    FROM document_legend_entries WHERE document_id = :doc ORDER BY page, kind, mark, wording
    """
)


async def insert_legend_entries(
    session: AsyncSession, document_id: UUID, entries: Sequence[LegendCandidate]
) -> int:
    """Inserts without a level. Returns how many rows were new; a repeat is a no-op.

    A wording over 1000 characters or a mark over 200 raises (CHECK); it is never truncated."""
    n = 0
    for e in entries:
        res = await session.execute(
            _INSERT,
            {
                "id": uuid7(),
                "doc": document_id,
                "page": e.page,
                "kind": e.kind,
                "mark": e.mark,
                "hint": e.mark_is_hint,
                "wording": e.wording,
                "evidence": e.evidence,
            },
        )
        n += int(getattr(res, "rowcount", 0) or 0)
    return n


async def fetch_legend_entries(session: AsyncSession, document_id: UUID) -> list[StoredLegendEntry]:
    return [StoredLegendEntry(*r) for r in await session.execute(_FETCH, {"doc": document_id})]


async def touch_confirm_legend_entry(
    session: AsyncSession, entry_id: UUID, level: str, reviewer: str, allowed: Sequence[str]
) -> str:
    """'confirmed', 'already_confirmed', 'unknown_entry' or 'not_allowed' (decided before the DB)."""
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, got {level!r}")
    if not reviewer.strip() or reviewer not in allowed:
        return "not_allowed"
    sql = text("SELECT confirm_legend_entry(:e, :l, :r)")
    out = str(await session.scalar(sql, {"e": entry_id, "l": level, "r": reviewer}))
    return "not_allowed" if out == "no_reviewer" else out


async def fetch_legend_entry_kind(session: AsyncSession, entry_id: UUID) -> str | None:
    sql = text("SELECT kind FROM document_legend_entries WHERE entry_id = :e")
    kind = await session.scalar(sql, {"e": entry_id})
    return None if kind is None else str(kind)


async def touch_confirm_lob_entry(
    session: AsyncSession, entry_id: UUID, code: str, reviewer: str, allowed: Sequence[str]
) -> str:
    """Same returns as the level function, plus 'wrong_kind'. The code is validated only by the
    database (FK to lines_of_business): an unknown code raises."""
    if not reviewer.strip() or reviewer not in allowed:
        return "not_allowed"
    sql = text("SELECT confirm_lob_entry(:e, :c, :r)")
    out = str(await session.scalar(sql, {"e": entry_id, "c": code, "r": reviewer}))
    return "not_allowed" if out == "no_reviewer" else out


async def touch_confirm_lob_codes(
    session: AsyncSession,
    entry_id: UUID,
    codes: Sequence[str],
    reviewer: str,
    allowed: Sequence[str],
) -> str:
    """Several codes for one printed line (migration 0043), set once. Same returns as the single-code
    function, plus 'no_codes'. An unknown code raises (FK to lines_of_business) and writes nothing."""
    if not reviewer.strip() or reviewer not in allowed:
        return "not_allowed"
    sql = text("SELECT confirm_lob_entry_codes(:e, CAST(:c AS text[]), :r)")
    out = str(await session.scalar(sql, {"e": entry_id, "c": list(codes), "r": reviewer}))
    return "not_allowed" if out == "no_reviewer" else out


_CODES = text(
    """
    SELECT e.page, e.wording, array_agg(DISTINCT x.code ORDER BY x.code) AS codes
    FROM document_legend_entries e
    CROSS JOIN LATERAL (SELECT e.code UNION SELECT c.code FROM legend_entry_codes c
                        WHERE c.entry_id = e.entry_id) AS x (code)
    WHERE e.document_id = :doc AND e.kind = 'lob' AND e.code IS NOT NULL
      AND e.confirmed_by IS NOT NULL
    GROUP BY e.page, e.wording
    """
)


async def fetch_confirmed_lob_codes(
    session: AsyncSession, document_id: UUID
) -> dict[tuple[int, str], tuple[str, ...]]:
    """(page, printed line) -> its confirmed codes, for THIS document only (ADR 0050: a superseded
    document is confirmed again, never carried over). An unconfirmed entry is absent, never empty."""
    rows = await session.execute(_CODES, {"doc": document_id})
    return {(page, wording): tuple(codes) for page, wording, codes in rows}
