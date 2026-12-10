"""The reader bake-off's counts, in code and pure (owner ruling 2026-12-09). Each count is a different
claim, and a rate with nothing under it is None, never 0.0: "no data" must not read as "all wrong"."""

import pytest

from core.chunking.reader_score import (
    agreement,
    named_labels,
    rate,
    score_page,
    spread,
)
from core.chunking.vision import norm
from core.chunking.vision_schema import PageReading, ReadList, ReadRow, ReadTable
from tests.unit.pdf_builders import text_page

pytestmark = pytest.mark.unit
PAGE = text_page(1, ["Row 1", "Row 2", "Row 3"], ["Column A"], {})


def lists(*items: str) -> PageReading:
    return PageReading(lists=[ReadList(heading="Row 1", items=list(items))])


def test_the_named_labels_are_the_list_items_and_the_innermost_table_row_labels() -> None:
    r = PageReading(
        tables=[ReadTable(columns=["Column A"], rows=[ReadRow(label="Row 2", values=[None])])],
        lists=[ReadList(heading="Row 1", items=["Row 3"])],
    )
    assert named_labels(r) == ["Row 3", "Row 2"]


def test_a_label_the_page_does_not_print_is_named_but_not_verified() -> None:
    s = score_page(lists("Row 2", "Row 99"), PAGE)
    assert (s.named, s.verified) == (2, 1)


def test_a_reading_with_nothing_on_it_is_empty_not_a_zero_rate() -> None:
    s = score_page(PageReading(), PAGE)
    assert (s.named, s.verified) == (0, 0) and rate(s.verified, s.named) is None


def test_a_label_that_fails_only_by_spacing_is_counted_apart() -> None:
    """The page prints "Row 1"; a model that returns "Row1" is wrong by whitespace only. Counted on its
    own so a hyphen or a join does not hide in the fabrication rate."""
    s = score_page(lists("Row1"), PAGE)
    assert (s.verified, s.spacing_only) == (0, 1)


def test_uncertain_is_counted_and_never_adds_to_named() -> None:
    s = score_page(PageReading(uncertain=["blurred line"], lists=[]), PAGE)
    assert (s.uncertain, s.named) == (1, 0)


def test_a_rate_is_none_when_there_is_nothing_to_divide() -> None:
    assert rate(1, 0) is None and rate(0, 4) == 0.0 and rate(3, 4) == 0.75


def test_spread_needs_two_runs_and_is_the_half_range() -> None:
    assert spread([0.9]) is None and spread([]) is None
    assert spread([0.8, 0.9, None]) == pytest.approx(0.05)  # None is a run with no data, skipped


def test_agreement_is_recall_and_precision_against_the_key_as_normalised_multisets() -> None:
    recall, precision = agreement(["A b", "C", "C"], ["a  B", "C", "D"])
    assert (recall, precision) == (pytest.approx(2 / 3), pytest.approx(2 / 3))
    assert agreement([], ["x"]) == (None, 0.0)


def test_a_line_break_or_a_hyphen_inside_a_label_does_not_change_what_it_is() -> None:
    """Owner's suspicion on Pixtral's 0 of 24: the comparison, not the model. Whitespace of any kind
    collapses and a hyphen reads as a space, on both sides, so these are the same label."""
    assert norm("Electrical Equipment\nDistributors") == norm("Electrical  Equipment Distributors")
    assert norm("Self-storage") == norm("Self storage")


def test_a_label_that_is_an_empty_string_is_counted_as_empty_not_as_named() -> None:
    """Pixtral's 24 'named' were 24 empty strings: nothing to verify, so 0 of 24 read as fabrication.
    An empty label is its own count and stays out of the verify rate's denominator."""
    s = score_page(lists("", "  ", "Row 2"), PAGE)
    assert (s.named, s.verified, s.empty) == (1, 1, 2)


def test_a_label_of_only_punctuation_or_a_bullet_is_blank_and_never_verifies() -> None:
    """Owner, 2026-12-10: a blank must never pass as found on the page (an empty string is in every
    text). A bullet or a dash alone normalises to nothing and is counted as blank."""
    s = score_page(lists("•", "—", "Row 2"), PAGE)
    assert (s.named, s.verified, s.empty) == (1, 1, 2) and s.verified_labels == ("Row 2",)
