"""The page reader's level table, from THIS document's confirmed entries only (ADR 0054).

A level exists only once a named human confirmed it, once (ADR 0050). This table holds the confirmed
`legend` and `heading` entries of the one document being read: never another document's (no pre-fill),
and never a carrier table (the old ones are deleted, ADR 0056). It is keyed by the wording as printed,
with no carrier key (a per-carrier key is a carrier branch in disguise). A wording confirmed with two different levels on one document gives no level: the
contradiction is the person's to fix, never a pick.
"""

from collections.abc import Iterable

from core.enrichment.levels import LevelRow, LevelTable, norm
from core.models.legend import StoredLegendEntry

CONFIRMED_ENTRY = "confirmed_entry"  # a row's level_evidence: f"{CONFIRMED_ENTRY}:{entry_id}"
LEVEL_KINDS = ("legend", "heading", "mark")  # mark: ADR 0058 option 1


def level_table(entries: Iterable[StoredLegendEntry], confidence: float) -> LevelTable:
    """Pure. The caller passes ONE document's entries; the first confirming entry is the evidence."""
    rows: LevelTable = {}
    clash: set[str] = set()
    for e in entries:
        if e.kind not in LEVEL_KINDS or e.level is None or e.confirmed_by is None:
            continue
        key = norm(e.wording)
        if not key[1]:
            continue
        row = LevelRow(e.level, confidence, f"{CONFIRMED_ENTRY}:{e.entry_id}")
        if rows.setdefault(key, row).level != row.level:
            clash.add(key)
    return {k: v for k, v in rows.items() if k not in clash}
