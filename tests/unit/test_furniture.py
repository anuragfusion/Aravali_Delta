"""Page furniture (ADR 0050, parser plan F5): repeated text is furniture in a page's top and bottom
margins, not wherever it sits. In-memory words with neutral text and fictitious boxes; no appetite
content."""

import pytest

from core.models.blocks import BBox, Word
from core.parsing.furniture import is_mark, number_shape, page_furniture

pytestmark = pytest.mark.unit
HEADER, FOOTER = "Running header", "Running footer"
REPEATED = frozenset({HEADER, FOOTER, "Repeated sentence part", "Col A", "Col B", "NA", "•"})


def run(text: str, y: float, x: float = 50.0) -> Word:
    return Word(text, BBox(x, y, x + 6 * len(text), y + 10))


def furniture_text(
    words: list[Word], repeated: frozenset[str] = REPEATED, numbered: frozenset[str] = frozenset()
) -> list[str]:
    return sorted(w.text for w in page_furniture(words, repeated, numbered))


def test_repeated_lines_at_the_top_and_the_bottom_of_a_page_are_furniture() -> None:
    words = [run(HEADER, 20), run("Unique body line", 100), run(FOOTER, 780)]
    assert furniture_text(words) == [FOOTER, HEADER]


def test_a_repeated_run_inside_a_body_line_stays_text() -> None:
    """Real: QBE repeats the second half of its opening sentence on every page; as furniture it was
    cut out of each page, leaving the sentence broken in two."""
    words = [
        run(HEADER, 20),
        run("Unique start", 100),
        run("Repeated sentence part", 100, x=200),
        run("Unique end", 200),
    ]
    assert furniture_text(words) == [HEADER]


def test_a_wholly_repeated_line_between_lines_of_the_pages_own_stays_text() -> None:
    words = [run("Unique top", 20), run("Col A", 100), run("Col B", 100, x=200), run("Unique bottom", 200)]  # fmt: skip
    assert furniture_text(words) == []


def test_peeling_stops_at_the_first_line_with_text_of_the_pages_own() -> None:
    words = [run(HEADER, 20), run("Unique", 100), run("Col A", 150), run("Unique too", 200), run(FOOTER, 780)]  # fmt: skip
    assert furniture_text(words) == [FOOTER, HEADER]


def test_on_a_line_with_a_repeated_mark_the_repeated_runs_stay_out() -> None:
    """A grid row whose marks prose cannot read (Penn National colours its bullets): without them,
    "NA" alone would read as the whole row's answer, so the row keeps the old rule."""
    row = [run("Unique item", 100), run("•", 100, x=300), run("NA", 100, x=340), run("•", 100, x=380)]  # fmt: skip
    words = [run("Unique top", 20), *row, run("Unique bottom", 200)]
    assert furniture_text(words) == ["NA", "•", "•"]


def test_a_footer_whose_page_number_changes_still_peels() -> None:
    words = [run("Unique body", 100), run(FOOTER, 780), run("Page 7 of 25", 780, x=400)]
    assert furniture_text(words, numbered=frozenset({"Page # of #"})) == [FOOTER]
    assert furniture_text(words) == []  # without the numbered shapes the line has text of its own


def test_a_symbol_in_a_margin_line_does_not_stop_the_peel() -> None:
    words = [run("|", 20), run(HEADER, 20, x=200), run("Unique body", 100)]
    assert furniture_text(words) == [HEADER]


def test_a_page_of_nothing_but_repeated_lines_is_all_furniture() -> None:
    assert furniture_text([run(HEADER, 20), run(FOOTER, 780)]) == [FOOTER, HEADER]


def test_text_that_does_not_repeat_is_never_furniture() -> None:
    assert furniture_text([run("Unique", 20)]) == []
    assert page_furniture([run(HEADER, 20)], frozenset(), frozenset()) == frozenset()


def test_number_shape_masks_every_run_of_digits() -> None:
    assert number_shape(" Page 7 of 25 ") == "Page # of #" == number_shape("Page 12 of 25")


def test_a_mark_is_a_repeated_lone_character_or_a_run_without_letters_or_digits() -> None:
    rep = frozenset({"•", "n", "--", "NA", "Col A"})
    assert is_mark("•", rep) and is_mark("n", rep) and is_mark("--", rep)
    assert not is_mark("NA", rep) and not is_mark("Col A", rep) and not is_mark("x", rep)
