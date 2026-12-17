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


# ---- from the reader's entries and a person's confirmations (ADR 0056: no carrier wording table) ----

from core.enrichment.decline import reader_entries  # noqa: E402
from core.enrichment.legend_candidates import LegendCandidate  # noqa: E402
from core.enrichment.levels import LevelRow  # noqa: E402


def _found(kind: str, wording: str) -> LegendCandidate:
    return LegendCandidate(1, kind, None, False, wording, wording)


def test_a_confirmed_declined_mark_lets_the_document_express_a_decline() -> None:
    table = {"mark glyph u25a0 c00000": LevelRow("declined", 0.9, "e")}
    found = [_found("mark", "mark glyph u25a0 c00000"), _found("legend", "Preferred")]
    assert can_express_decline(reader_entries(found, table)) is True


def test_an_unconfirmed_legend_entry_leaves_the_answer_unknown_never_false() -> None:
    """Invariant 17: a wording nobody confirmed is not a level, so the answer is not known."""
    table = {"preferred": LevelRow("target", 0.9, "e")}
    found = [_found("legend", "Preferred"), _found("legend", "Ineligible")]
    assert can_express_decline(reader_entries(found, table)) is None


def test_every_rating_confirmed_and_none_declined_cannot_express_a_decline() -> None:
    table = {"preferred": LevelRow("target", 0.9, "e")}
    assert can_express_decline(reader_entries([_found("legend", "Preferred")], table)) is False


def test_headings_and_lines_of_business_rate_nothing() -> None:
    found = [_found("heading", "We write"), _found("lob", "WC")]
    assert reader_entries(found, {}) == []


def test_a_wording_confirmed_unknown_is_still_not_known() -> None:
    table = {"maybe": LevelRow("unknown", 0.9, "e")}
    assert can_express_decline(reader_entries([_found("legend", "Maybe")], table)) is None
