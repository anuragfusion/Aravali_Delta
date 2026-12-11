from dataclasses import fields

from core.chunking.route import Route, route_for
from core.models.blocks import BBox, Page, Shape, Word


def page(words: tuple[Word, ...] = (), shapes: tuple[Shape, ...] = ()) -> Page:
    return Page(1, 600.0, 800.0, words, shapes)


def word(text: str, x: float = 100.0, y: float = 100.0) -> Word:
    return Word(text, BBox(x, y, x + 10 * len(text), y + 10))


def square(x: float, colour: str) -> Shape:
    return Shape(BBox(x, 200.0, x + 9.0, 209.0), colour, None)


def test_every_page_still_goes_to_the_sections_reader() -> None:
    assert {f.name for f in fields(Route)} == {"matrix", "legend"}


def test_a_page_with_a_legend_routes_legend() -> None:
    assert route_for(page((word("Key: Y=class-A N=class-B"),))).legend is True


def test_a_plain_page_routes_neither() -> None:
    assert route_for(page((word("class-A"), word("class-B", y=130.0)))) == Route(False, False)


def test_a_page_with_marks_and_no_legend_routes_matrix_only() -> None:
    marks = (square(100.0, "00aa00"), square(200.0, "cc0000"))
    assert route_for(page(shapes=marks)) == Route(matrix=True, legend=False)
