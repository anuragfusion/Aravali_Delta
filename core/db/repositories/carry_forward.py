"""What a person confirmed on OLDER revisions of the same GLOBAL source (ADR 0050 addendum). Read only."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.enrichment.carry_forward import Known

# A lob entry's codes: its own `code` plus any in legend_entry_codes (a line confirmed with several).
_KNOWN = text(
    """
    SELECT e.kind, e.mark, e.wording, e.level,
      ARRAY(SELECT x FROM (SELECT e.code UNION SELECT c.code FROM legend_entry_codes c
                           WHERE c.entry_id = e.entry_id) t (x) WHERE x IS NOT NULL ORDER BY x),
      e.confirmed_by, e.confirmed_at
    FROM document_legend_entries e
    JOIN documents old ON old.document_id = e.document_id AND old.tenant_id = 'GLOBAL'
    JOIN documents cur ON cur.document_id = :doc AND cur.tenant_id = 'GLOBAL'
                      AND cur.source_id = old.source_id AND old.revision < cur.revision
    WHERE e.confirmed_by IS NOT NULL AND e.kind IN ('legend', 'lob')
    """
)


async def fetch_known_confirmations(session: AsyncSession, document_id: UUID) -> list[Known]:
    out = []
    for kind, mark, wording, level, codes, by, at in await session.execute(
        _KNOWN, {"doc": document_id}
    ):
        values = (level,) if kind == "legend" else tuple(codes)
        if values and values[0] is not None:
            out.append(Known(kind, mark, wording, values, by, at))
    return out
