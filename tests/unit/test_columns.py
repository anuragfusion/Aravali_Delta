"""F4 (ADR 0050): two columns of paragraphs are read left column first, not straight across.
In-memory pages with neutral words and fictitious boxes; no appetite content."""

import pytest

from core.models.blocks import BBox, Page, Word
from core.parsing.prose import prose_sections

pytestmark = pytest.mark.unit


def run(text: str, x: float, y: float, h: float = 10.0) -> Word:
    return Word(text, BBox(x, y, x + 6 * len(text), y + h))


def two_sided(y0: float, n: int, left: str = "left column line", right: str = "right column line") -> list[Word]:  # fmt: skip
    """`n` lines of a left column at x 50 and a right column at x 330: a gutter of about 100 points."""
    words = []
    for i in range(n):
        words += [
            run(f"{left} {i} of text", 50, y0 + 12 * i),
            run(f"{right} {i} of text", 330, y0 + 12 * i),
        ]
    return words


def text_of(*words: Word) -> str:
    """All prose in reading order, across sections (a heading line starts a new one)."""
    sections = prose_sections([Page(1, 600.0, 800.0, tuple(words), ())], {}, {})
    return "\n".join(f"{s.heading}\n" + "\n".join(s.paras) for s in sections)


def test_two_columns_of_paragraphs_read_left_column_first() -> None:
    t = text_of(*two_sided(100, 4))
    assert t.index("left column line 3") < t.index("right column line 0")


def test_the_right_column_starts_a_new_paragraph() -> None:
    [s] = prose_sections([Page(1, 600.0, 800.0, tuple(two_sided(100, 4)), ())], {}, {})
    assert len(s.paras) == 2 and s.paras[1].startswith("right column line 0")


def test_a_full_width_line_stays_between_two_column_regions() -> None:
    wide = run("a full width line of body text that crosses the gutter between them", 50, 160)
    t = text_of(*two_sided(100, 4), wide, *two_sided(180, 4, "lower left", "lower right"))
    assert t.index("right column line 3") < t.index("a full width line") < t.index("lower left 0")


def test_a_short_label_form_is_not_split_into_columns() -> None:
    """Labels on the left, values on the right: splitting would separate each label from its value."""
    form = []
    for i in range(4):
        form += [
            run(f"Item {i}:", 50, 100 + 12 * i),
            run(f"the value of item {i} in a sentence", 330, 100 + 12 * i),
        ]
    t = text_of(*form)
    assert "Item 0: the value of item 0" in t


def test_fewer_than_three_two_sided_lines_are_not_split() -> None:
    t = text_of(*two_sided(100, 2))
    assert t.index("right column line 0") < t.index("left column line 1")


def test_a_heading_line_ends_a_column_region() -> None:
    heading = Word("Section heading", BBox(50, 160, 140, 180))  # 20 points tall: a heading here
    t = text_of(*two_sided(100, 4), heading, *two_sided(190, 4, "lower left", "lower right"))
    assert t.index("right column line 3") < t.index("lower left 0")


# ---- F4b: columns whose baselines do not line up ---------------------------------------------------


def staggered(y0: float, n: int, left: str = "left column line", right: str = "right column line") -> list[Word]:  # fmt: skip
    """Two columns whose lines sit at different heights: every line holds one column only. Real:
    Utica's specialty pages, where the right column's leading drifts below the left's."""
    words = []
    for i in range(n):
        words += [
            run(f"{left} {i} of text", 50, y0 + 12 * i),
            run(f"{right} {i} of text", 330, y0 + 6 + 12 * i),
        ]
    return words


def test_staggered_columns_of_paragraphs_read_left_column_first() -> None:
    t = text_of(*staggered(100, 5))
    assert t.index("left column line 4") < t.index("right column line 0")


def test_staggered_columns_count_as_evidence_beside_a_few_merged_lines() -> None:
    """F4 found the gutter from merged lines higher up; below a heading, a region of staggered lines
    only. Before F4b that region was read straight across, column lines interleaved."""
    heading = Word("Section heading", BBox(50, 160, 140, 180))
    t = text_of(*two_sided(100, 4), heading, *staggered(200, 5, "lower left", "lower right"))
    assert t.index("lower left 4") < t.index("lower right 0")


def test_a_staggered_short_label_list_beside_paragraphs_is_left_as_it_is() -> None:
    """Short entries on one side (a sidebar of values) fail the paragraph test, as F4's forms do."""
    words = []
    for i in range(5):
        words += [run(f"$1{i}M", 50, 100 + 12 * i), run(f"a sentence of body text number {i}", 330, 106 + 12 * i)]  # fmt: skip
    t = text_of(*words)
    assert t.index("a sentence of body text number 0") < t.index("$11M")


def test_one_column_with_a_short_note_beside_it_is_not_split() -> None:
    words = [run(f"a single column of body text {i}", 50, 100 + 12 * i) for i in range(6)]
    words.append(run("a note beside the column in the margin", 330, 130))
    t = text_of(*words)
    assert t.index("a single column of body text 2") < t.index("a note beside the column")
