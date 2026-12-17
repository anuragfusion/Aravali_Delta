"""Can a document say "declined" at all (ADR 0028 decision 2)? Computed from its legend, never read
by a model. Whatever the answer, a class that is absent from a document is never declined by it.

The legend is what the page reader found (legend wordings and measured mark groups) and the level of
each is only the one a named person confirmed for this document (ADR 0050, 0054, 0058). There is no
carrier wording table (ADR 0056)."""

from collections.abc import Iterable, Mapping, Sequence

from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.levels import LevelRow, norm
from core.models.appetite import LegendEntry

UNMAPPED = (None, "unknown")
RATING_KINDS = ("legend", "mark")  # a heading or a line of business rates nothing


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


def reader_entries(
    found: Iterable[LegendCandidate], table: Mapping[str, LevelRow]
) -> list[LegendEntry]:
    """Each legend wording or mark group the reader found rates; its level is the confirmed one, None
    until a person confirms it (so the answer stays unknown, never a guessed False)."""
    out: list[LegendEntry] = []
    for c in found:
        if c.kind in RATING_KINDS:
            row = table.get(norm(c.wording))
            out.append(LegendEntry("rating", None if row is None else row.level))
    return out
