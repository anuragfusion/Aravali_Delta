"""F3a (ADR 0050): heading lines stacked with no text between them join into one heading; the one
above is never dropped. In-memory pages with neutral words and fictitious boxes; no appetite content."""

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
CFG = ChunkConfig("carrier_published")


def run(text: str, y: float, h: float = 10.0, x: float = 50.0) -> Word:
    return Word(text, BBox(x, y, x + 6 * len(text), y + h))


def head(text: str, y: float) -> Word:
    return run(text, y, h=20.0)


def body(y0: float, n: int = 4) -> list[Word]:
    return [run(f"body line {i} of plain text", y0 + 12 * i) for i in range(n)]


def prose(*pages: list[Word]) -> list[IncomingChunk]:
    d = ParsedDocument(
        tuple(Page(i + 1, 600.0, 800.0, tuple(ws), ()) for i, ws in enumerate(pages)), "test", "0"
    )
    return [c for c in chunk_document(d, analyse(d), CFG) if c.chunk_kind == "prose"]


def test_two_stacked_heading_lines_are_one_heading_over_the_text() -> None:
    [c] = prose([head("Alpha heading", 100), head("Beta heading", 125), *body(150)])
    assert c.display_path == "Alpha heading Beta heading" and c.text.startswith("body line 0")


def test_three_stacked_lines_join_in_reading_order() -> None:
    page = [head("Alpha", 100), head("Beta", 125), head("Gamma", 150), *body(175)]
    assert [c.display_path for c in prose(page)] == ["Alpha Beta Gamma"]


def test_a_heading_with_text_under_it_is_not_joined_to_the_next() -> None:
    page = [head("Alpha heading", 100), *body(125, 2), head("Beta heading", 160), *body(185, 2)]
    assert [c.display_path for c in prose(page)] == ["Alpha heading", "Beta heading"]


def test_a_heading_at_the_foot_of_a_page_joins_the_first_heading_of_the_next() -> None:
    first = [*body(100), head("Alpha heading", 760)]
    second = [head("Beta heading", 50), *body(75)]
    chunks = prose(first, second)
    assert [(c.display_path, c.page_start) for c in chunks] == [
        ("Document", 1),
        ("Alpha heading Beta heading", 2),
    ]


def test_a_heading_line_that_carries_its_first_item_is_not_joined() -> None:
    label = [head("LABEL", 100), run("first item", 105, x=300)]  # one baseline: the c7 split
    page = [*label, head("Beta heading", 130), *body(155)]
    assert [(c.display_path, c.text) for c in prose(page)][0] == ("LABEL", "first item")
    assert [c.display_path for c in prose(page)][1] == "Beta heading"
