"""Can a document say "declined" at all (ADR 0028 decision 2)? Computed from its legend, never read
by a model. The point is what each answer does to a class that is NOT in the document: nothing."""

import pytest

from core.enrichment.decline import can_express_decline
from core.models.appetite import LegendEntry

pytestmark = pytest.mark.unit


def rating(level: str | None) -> LegendEntry:
    return LegendEntry("rating", level)


def test_a_legend_with_a_declined_entry_can_express_a_decline() -> None:
    assert can_express_decline([rating("target"), rating("declined")]) is True


def test_a_declined_entry_wins_even_when_another_entry_is_unmapped() -> None:
    assert can_express_decline([rating("declined"), rating(None)]) is True


def test_no_legend_at_all_cannot_express_a_decline() -> None:
    """The Hartford class lists: they say what is written, never what is refused."""
    assert can_express_decline([]) is False


def test_a_fully_mapped_legend_with_no_declined_entry_cannot_express_a_decline() -> None:
    assert can_express_decline([rating("target"), rating("restricted")]) is False


def test_an_unmapped_rating_entry_makes_it_unknown_never_false() -> None:
    """Invariant 17: we do not know, and that is not "no". These documents go to review."""
    assert can_express_decline([rating("target"), rating(None)]) is None


def test_the_unknown_level_counts_as_unmapped() -> None:
    assert can_express_decline([rating("target"), rating("unknown")]) is None


def test_a_modifier_is_not_a_rating_and_never_makes_a_legend_unmapped() -> None:
    """Chubb's "+" and AmTrust's "*" add a condition or a line. They have no level by design."""
    assert can_express_decline([rating("target"), LegendEntry("modifier", None)]) is False
    assert can_express_decline([LegendEntry("modifier", None)]) is False


def test_not_applicable_is_a_mapped_level_that_is_not_a_decline() -> None:
    assert can_express_decline([rating("target"), rating("not_applicable")]) is False
