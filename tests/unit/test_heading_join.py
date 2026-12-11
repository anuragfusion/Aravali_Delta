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


def long_head(i: int, y: float) -> Word:
    """A heading-size line of 50 characters: two join (101), a third would pass 120."""
    return head((f"Heading {i} " + "alpha " * 7).strip(), y)


def test_a_stack_too_long_for_a_heading_keeps_its_start_and_its_rest_is_text() -> None:
    """F3b: a heading is shorter than 120 characters; the overflowing line starts the text."""
    page = [long_head(1, 100), long_head(2, 125), long_head(3, 150), *body(175)]
    [c] = prose(page)
    assert c.display_path == f"{long_head(1, 0).text} {long_head(2, 0).text}"
    assert c.text.startswith(long_head(3, 0).text) and "body line 0" in c.text


def test_the_rest_of_an_overlong_stack_is_text_not_new_headings() -> None:
    page = [long_head(i, 100 + 25 * i) for i in range(1, 6)] + body(260)
    [c] = prose(page)
    assert all(long_head(i, 0).text in c.text for i in (3, 4, 5))


def test_a_body_line_ends_the_overflow_and_a_later_heading_starts_normally() -> None:
    page = [long_head(1, 100), long_head(2, 125), long_head(3, 150), *body(175)]
    page += [
        head("Beta heading", 230),
        *body(255),
    ]  # body lines are most of the page, as in a guide
    assert [c.display_path for c in prose(page)][1] == "Beta heading"


def test_a_single_line_of_120_characters_or_more_is_never_a_heading() -> None:
    wide = head("gamma " * 21, 100)  # 126 characters at heading size: text, as before F3b
    [c] = prose([wide, *body(125)])
    assert c.display_path == "Document" and c.text.startswith("gamma")


def field_line(label: str, value: str, y: float) -> list[Word]:
    """A form field: a heading-size label and a smaller value on one baseline."""
    return [head(label, y), run(value, y + 5, x=300)]


def test_a_colon_ended_label_with_its_value_stays_text_under_the_section() -> None:
    """F3c (D2): "TERRITORY: Nationwide" is content, not a heading of its own."""
    page = [
        head("Section heading", 100),
        *field_line("TERRITORY:", "Nationwide", 125),
        *body(150, 6),
    ]
    [c] = prose(page)
    assert c.display_path == "Section heading" and "TERRITORY: Nationwide" in c.text


def test_several_form_fields_make_one_chunk() -> None:
    page = [head("Section heading", 100), *field_line("TERRITORY:", "Nationwide", 125)]
    page += [*field_line("ATTACHMENT:", "Primary", 150), *field_line("RESTRICTIONS:", "None", 175)]
    [c] = prose([*page, *body(200, 6)])
    assert all(
        f in c.text for f in ("TERRITORY: Nationwide", "ATTACHMENT: Primary", "RESTRICTIONS: None")
    )


def test_a_label_without_a_colon_still_heads_its_items() -> None:
    """Level lists ("NOT IN SCOPE" beside its first item) keep the c7 reading: label as heading."""
    page = [*field_line("NOT IN SCOPE", "first item", 100), *body(130, 6)]
    [c] = prose(page)
    assert c.display_path == "NOT IN SCOPE" and c.text.startswith("first item")
