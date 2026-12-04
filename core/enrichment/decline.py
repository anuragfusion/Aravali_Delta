"""Can a document say "declined" at all (ADR 0028 decision 2)? Computed from its legend, never read
by a model. Whatever the answer, a class that is absent from a document is never declined by it."""

from collections.abc import Sequence

from core.models.appetite import LegendEntry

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
