"""The document profile (ADR 0050): the body style and the body line gap, measured from the document.
In-memory pages with neutral words and fictitious fonts; no appetite content."""

from typing import Any

import pytest

from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.profile import DocumentProfile, Style
from core.parsing.profile import font_family, measure, style_of

pytestmark = pytest.mark.unit
BODY = Style(10, False, "body", None)


def w(text: str, x: float, y: float, **kw: Any) -> Word:
    """A run of text: h (10), bold (False), font ("XYZABC+Body-Regular") and rotation (0) by keyword."""
    box = BBox(x, y, x + 6 * len(text), y + kw.get("h", 10.0))
    font = kw.get("font", "XYZABC+Body-Regular")
    return Word(text, box, kw.get("rotation", 0.0), kw.get("bold", False), None, font)


def doc(*pages: list[Word]) -> ParsedDocument:
    return ParsedDocument(
        tuple(Page(i + 1, 600.0, 800.0, tuple(ws), ()) for i, ws in enumerate(pages)), "test", "0"
    )


def body_lines(y0: float, n: int, pitch: float = 12.0) -> list[Word]:
    return [w("alpha beta gamma delta", 50, y0 + i * pitch) for i in range(n)]


@pytest.mark.parametrize(
    ("name", "family"),
    [("JJIIXP+Lato-Bold", "lato"), ("TrustSans-Regular", "trustsans"), ("ArialNarrow", "arialnarrow"),
     ("Helvetica,Bold", "helvetica"), (None, None), ("", None)],
)  # fmt: skip
def test_a_font_name_comes_down_to_its_family(name: str | None, family: str | None) -> None:
    assert font_family(name) == family


def test_a_style_is_the_box_height_to_the_nearest_point_with_weight_family_and_colour() -> None:
    assert style_of(w("x", 0, 0, h=11.5)) == Style(12, False, "body", None)
    assert style_of(w("x", 0, 0, h=12.4, bold=True, font="Head-Bold")) == Style(
        12, True, "head", None
    )


def test_the_body_is_the_style_with_the_most_characters_not_the_largest() -> None:
    p = measure(
        doc([w("Big Title", 50, 20, h=24, bold=True, font="Head-Bold"), *body_lines(100, 5)])
    )
    assert p.body == BODY and p.styles[0] == (BODY, 5 * 22) and 0.9 < p.body_share < 1.0


def test_rotated_text_is_left_out_of_the_profile() -> None:
    long_rotated = w("a rotated label much longer than the body text " * 3, 500, 100, rotation=90.0)
    p = measure(doc([*body_lines(100, 2), long_rotated]))
    assert p.body == BODY and all(s.height == 10 for s, _ in p.styles)


def test_the_body_gap_is_the_median_gap_between_body_lines_without_paragraph_breaks() -> None:
    page = [*body_lines(100, 3), *body_lines(300, 2)]  # gaps 2, 2, then 176 (a break), then 2
    assert measure(doc(page)).body_gap == 2.0


def test_lines_set_in_another_style_do_not_count_toward_the_body_gap() -> None:
    page = [*body_lines(100, 2), w("Heading", 50, 130, h=16, bold=True), *body_lines(160, 1)]
    assert measure(doc(page, body_lines(100, 1))).body_gap == 2.0


def test_a_document_with_no_text_has_an_empty_profile() -> None:
    assert measure(doc([], [w("  ", 0, 0)])) == DocumentProfile(None, 0.0, None, ())


def test_a_tie_goes_to_the_smaller_style_whatever_the_reading_order() -> None:
    a, b = w("aaaa", 50, 100, h=10), w("bbbb", 50, 300, h=12)
    assert measure(doc([a, b])).body == measure(doc([b, a])).body == BODY
