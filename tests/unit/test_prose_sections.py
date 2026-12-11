"""Prose layout in core/parsing (ADR 0050): the text outside every table as sections of paragraphs
under the heading above them. In-memory pages with neutral words and fictitious boxes."""

import pytest

from core.models.blocks import BBox, Page, ProseSection, Word
from core.parsing.prose import prose_sections

pytestmark = pytest.mark.unit


def run(text: str, y: float, h: float = 10.0, x: float = 50.0) -> Word:
    return Word(text, BBox(x, y, x + 6 * len(text), y + h))


def body(y0: float, n: int = 4) -> list[Word]:
    return [run(f"body line {i}", y0 + 12 * i) for i in range(n)]


def page(number: int, *words: Word) -> Page:
    return Page(number, 600.0, 800.0, tuple(words), ())


def test_a_section_carries_its_heading_its_paragraphs_and_the_page_its_text_began_on() -> None:
    [s] = prose_sections([page(2, run("Alpha heading", 100, h=20), *body(125))], {}, {})
    assert s == ProseSection(
        "Alpha heading", ("body line 0 body line 1 body line 2 body line 3",), 2
    )


def test_words_inside_a_table_area_are_not_prose() -> None:
    table = BBox(0, 300, 600, 400)
    pages = [page(1, *body(100), run("inside the table", 350))]
    [s] = prose_sections(pages, {1: [table]}, {})
    assert "inside the table" not in " ".join(s.paras)


def test_page_furniture_is_not_prose() -> None:
    footer = run("Footer line", 780)
    pages = [page(1, *body(100), footer)]
    [s] = prose_sections(pages, {}, {1: frozenset({footer})})
    assert "Footer line" not in " ".join(s.paras)


def test_furniture_is_left_out_of_its_own_page_only() -> None:
    footer = run("Footer line", 780)
    pages = [page(1, *body(100), footer), page(2, *body(100), footer)]
    first, second = prose_sections(pages, {}, {1: frozenset({footer})})
    assert "Footer line" not in " ".join(first.paras) and "Footer line" in " ".join(second.paras)


def test_a_section_never_spans_a_page_break() -> None:
    sections = prose_sections([page(1, *body(100)), page(2, *body(100))], {}, {})
    assert [(s.heading, s.page) for s in sections] == [("Document", 1), ("Document", 2)]
