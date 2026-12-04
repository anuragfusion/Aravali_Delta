"""Can a document say "declined" at all (ADR 0028 decision 2)? Computed from its legend, never read
by a model. Whatever the answer, a class that is absent from a document is never declined by it."""

from collections.abc import Sequence

from core.enrichment.appetite_rows import level_for
from core.models.appetite import LegendEntry
from core.models.tables import Matrix

UNMAPPED = (None, "unknown")


def can_express_decline(legend: Sequence[LegendEntry]) -> bool | None:
    """True: some entry's level is `declined`. False: no legend, or every rating is mapped and none is
    `declined`. None: a rating entry is unmapped, so we do not know (invariant 17). A modifier ("+",
    "*") rates nothing and is never unmapped."""
    ratings = [e for e in legend if e.role == "rating"]
    if any(e.level == "declined" for e in ratings):
        return True
    if any(e.level in UNMAPPED for e in ratings):
        return None
    return False


def legend_entries(matrices: Sequence[Matrix], carrier: str | None) -> list[LegendEntry]:
    """What the document's legends say, for `can_express_decline`. A swatch label is a rating whose
    level comes from the wording table (None when the table gives none). A glyph ("+", "*") modifies,
    so it rates nothing. A table read with no legend leaves the answer open: a legend may exist unread,
    and "no legend" is not "cannot decline" (invariant 17)."""
    out: list[LegendEntry] = []
    for m in matrices:
        if m.legend is None:
            out.append(LegendEntry("rating", None))
            continue
        for e in m.legend.entries:
            level, _ = level_for(e.label, carrier)
            out.append(LegendEntry("rating", None if level == "unknown" else level))
        out.extend(LegendEntry("modifier", None) for _ in m.legend.glyphs)
    return out
