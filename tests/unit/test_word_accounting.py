"""Word accounting (the reading report, parser plan F1): every run of text on a page gets exactly one
outcome. In-memory pages with neutral words and obviously fictitious boxes; no appetite content."""

import pytest

from core.chunking.checks import account_words
from core.models.blocks import BBox, Page, Word
from core.models.ingest import IncomingChunk
from core.models.tables import Finding, Matrix
from tests.unit.pdf_builders import word

pytestmark = pytest.mark.unit
TABLE = BBox(0, 0, 200, 100)


def page(*words: Word, number: int = 1) -> Page:
    return Page(number, 600.0, 800.0, tuple(words), ())


def matrix(quarantined: bool = False, number: int = 1) -> Matrix:
    m = Matrix(
        page=number, caption="", columns=(), rows=(), cells=(), legend=None, legend_page=None,
        footnotes=(), box=TABLE, accounted=(),
    )  # fmt: skip
    if quarantined:
        m.findings.append(Finding("error", "no_legend", "fictitious", number))
    return m


def chunk(text: str, page_no: int = 1, display: str = "Heading", quarantined: bool = False) -> IncomingChunk:  # fmt: skip
    return IncomingChunk(
        "hash", "slot", f"{display} > Text", display, 0, text, 1, "prose", "carrier_published",
        is_quarantined=quarantined, page_start=page_no,
    )  # fmt: skip


def outcome(w: Word, *, matrices: tuple[Matrix, ...] = (), chunks: tuple[IncomingChunk, ...] = (),
            furniture: frozenset[Word] = frozenset()) -> str:  # fmt: skip
    [acc] = account_words((page(w),), matrices, chunks, {1: furniture})
    got = [k for k in ("in_table", "quarantined", "in_chunk", "furniture", "rotated", "unaccounted")
           if getattr(acc, k)]  # fmt: skip
    assert len(got) == 1 and acc.words == 1
    return got[0]


def test_a_word_inside_a_table_the_reader_read_is_in_table() -> None:
    assert outcome(word("Alpha", 50, 50), matrices=(matrix(),)) == "in_table"


def test_a_word_inside_a_quarantined_table_is_quarantined() -> None:
    assert outcome(word("Alpha", 50, 50), matrices=(matrix(quarantined=True),)) == "quarantined"


def test_a_word_in_the_text_of_a_live_chunk_on_its_page_is_in_chunk() -> None:
    assert outcome(word("Alpha", 300, 300), chunks=(chunk("Beta Alpha Gamma"),)) == "in_chunk"


def test_a_heading_is_found_in_the_chunk_path_it_names() -> None:
    assert outcome(word("Alpha Beta", 300, 300), chunks=(chunk("Gamma", display="Alpha Beta"),)) == "in_chunk"  # fmt: skip


def test_a_heading_at_the_foot_of_a_page_is_found_in_the_next_pages_path() -> None:
    nxt = chunk("Gamma", page_no=2, display="Alpha Beta")
    assert outcome(word("Alpha Beta", 300, 780), chunks=(nxt,)) == "in_chunk"


def test_a_word_cited_to_another_page_is_not_found() -> None:
    assert outcome(word("Alpha", 300, 300), chunks=(chunk("Alpha", page_no=3),)) == "unaccounted"


def test_a_quarantined_chunk_is_not_searchable_so_its_words_are_not_found() -> None:
    hidden = chunk("Alpha", quarantined=True)
    assert outcome(word("Alpha", 300, 300), chunks=(hidden,)) == "unaccounted"


def test_page_furniture_not_in_any_chunk_is_furniture() -> None:
    footer = word("Footer line", 300, 790)
    assert outcome(footer, furniture=frozenset({footer})) == "furniture"


def test_furniture_that_also_reached_a_chunk_on_this_page_is_in_chunk() -> None:
    footer, kept = word("Footer line", 300, 790), chunk("Footer line", display="Repeated page text")
    assert outcome(footer, chunks=(kept,), furniture=frozenset({footer})) == "in_chunk"


def test_repeated_text_that_is_not_furniture_on_its_page_is_not_counted_as_furniture() -> None:
    """Furniture is decided per page and per run (parser plan F5), not by the text alone."""
    assert outcome(word("Footer line", 300, 400)) == "unaccounted"


def test_rotated_text_not_in_any_chunk_is_rotated() -> None:
    assert outcome(word("Alpha", 300, 300, rotation=90.0)) == "rotated"


def test_a_short_word_must_match_a_whole_token() -> None:
    assert outcome(word("NY", 300, 300), chunks=(chunk("Company"),)) == "unaccounted"
    assert outcome(word("NY,", 300, 300), chunks=(chunk("CT, NY and NJ"),)) == "in_chunk"


def test_a_word_split_by_a_line_end_hyphen_is_found_in_the_joined_word() -> None:
    chunks = (chunk("an international list"),)
    assert outcome(word("inter-", 300, 300), chunks=chunks) == "in_chunk"
    assert outcome(word("national", 300, 312), chunks=chunks) == "in_chunk"


def test_a_run_with_no_letter_or_digit_is_not_counted() -> None:
    [acc] = account_words((page(word("•", 10, 10), word("|", 20, 10)),), (), (), {})
    assert acc.words == 0 and acc.unaccounted == 0


def test_the_outcomes_add_up_and_unaccounted_runs_are_sampled() -> None:
    words = (word("Alpha", 50, 50), word("Beta", 300, 300), word("Gamma", 300, 400), word("Delta", 300, 500, rotation=90.0))  # fmt: skip
    [acc] = account_words((page(*words),), (matrix(),), (chunk("Beta"),), {})
    parts = (
        acc.in_table
        + acc.quarantined
        + acc.in_chunk
        + acc.furniture
        + acc.rotated
        + acc.unaccounted
    )
    assert acc.words == 4 and parts == 4
    assert (acc.in_table, acc.in_chunk, acc.rotated, acc.unaccounted) == (1, 1, 1, 1)
    assert acc.sample == ("Gamma",)


def test_only_tables_on_the_same_page_count() -> None:
    w = word("Alpha", 50, 50)
    [p1, p2] = account_words((page(w), page(w, number=2)), (matrix(number=2),), (), {})
    assert (p1.in_table, p1.unaccounted) == (0, 1) and (p2.in_table, p2.unaccounted) == (1, 0)
