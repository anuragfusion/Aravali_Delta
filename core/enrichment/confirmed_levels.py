"""The page reader's level table, from THIS document's confirmed entries only (ADR 0054).

A level exists only once a named human confirmed it, once (ADR 0050). This table holds the confirmed
`legend` and `heading` entries of the one document being read: never another document's (no pre-fill),
never `seeds/level_words.csv`, never `wording.LEVELS`. It is keyed by the wording as printed, with no
carrier key (a per-carrier key is a carrier branch in disguise): `resolve_level` then finds it for any
carrier. A wording confirmed with two different levels on one document gives no level: the
contradiction is the person's to fix, never a pick.
"""

from collections.abc import Iterable

from core.enrichment.level_words import Key, LevelRow
from core.enrichment.wording import norm  # the key `level_words.level_for_word` looks a word up by
from core.models.legend import StoredLegendEntry

CONFIRMED_ENTRY = "confirmed_entry"  # a row's level_evidence: f"{CONFIRMED_ENTRY}:{entry_id}"
LEVEL_KINDS = ("legend", "heading", "mark")  # mark: ADR 0058 option 1


def level_table(entries: Iterable[StoredLegendEntry], confidence: float) -> dict[Key, LevelRow]:
    """Pure. The caller passes ONE document's entries; the first confirming entry is the evidence."""
    rows: dict[Key, LevelRow] = {}
    clash: set[Key] = set()
    for e in entries:
        if e.kind not in LEVEL_KINDS or e.level is None or e.confirmed_by is None:
            continue
        key: Key = (None, norm(e.wording))
        if not key[1]:
            continue
        row = LevelRow(e.level, confidence, f"{CONFIRMED_ENTRY}:{e.entry_id}")
        if rows.setdefault(key, row).level != row.level:
            clash.add(key)
    return {k: v for k, v in rows.items() if k not in clash}
