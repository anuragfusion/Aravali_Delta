"""Chunk assembly: identity without ordinals, so one inserted row is one new chunk."""

from uuid import uuid4

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from core.hashing.delta import compute_delta
from core.models.ingest import DeltaConfig, LiveChunk
from tests.unit.pdf_builders import COLS, GREEN, Spec, doc, page

pytestmark = pytest.mark.unit
CFG = ChunkConfig("carrier_published")
DELTA = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=1000)  # isolate the diff from the halt


def chunks(rows: list[str]):  # type: ignore[no-untyped-def]
    marks = {(r, c): GREEN for r in range(len(rows)) for c in range(len(COLS))}
    d = doc(page(1, Spec(rows, COLS, marks)))
    return chunk_document(d, analyse(d), CFG)


def live(cs):  # type: ignore[no-untyped-def]
    return [LiveChunk(uuid4(), uuid4(), c.chunk_hash, c.slot_key, 1) for c in cs]


def test_inserting_a_row_at_the_top_of_a_200_row_table_is_exactly_one_new_row_chunk() -> None:
    rows = [f"Item {i:03d}" for i in range(200)]
    before = chunks(rows)
    after = chunks(["Item new", *rows])
    d = compute_delta(live(before), after, DELTA)
    new_rows = [c for c in d.to_embed if c.chunk_kind == "table_row"]
    assert len(new_rows) == 1 and new_rows[0].text.count("Item new") >= 1
    assert sum(1 for _, c in d.to_touch if c.chunk_kind == "table_row") == 200  # none re-hashed
    assert all(
        c.chunk_kind == "table_block" for _, c in d.replaced
    )  # only the table summary changes


def test_the_stable_path_has_no_row_number() -> None:
    for c in chunks(["Alpha", "Beta", "Gamma"]):
        if c.chunk_kind == "table_row":
            assert "key:" in c.stable_path and not any(
                ch.isdigit() for ch in c.stable_path.split("key:")[1]
            )


def test_a_repeated_row_key_gets_a_counter_in_the_slot_only() -> None:
    rows = [c for c in chunks(["Same", "Same", "Other"]) if c.chunk_kind == "table_row"]
    assert rows[0].stable_path == rows[1].stable_path
    assert rows[0].slot_key != rows[1].slot_key and len({c.slot_key for c in rows}) == 3


def test_each_row_chunk_holds_one_statement_per_populated_cell() -> None:
    row = next(c for c in chunks(["Alpha", "Beta"]) if c.chunk_kind == "table_row")
    assert [ln.split(":")[0].split(" - ")[-1] for ln in row.text.split("\n")[:3]] == COLS


def test_table_chunks_are_not_given_an_authority_or_a_jurisdiction_by_the_parser() -> None:
    c = next(c for c in chunks(["Alpha", "Beta"]) if c.chunk_kind == "table_row")
    assert c.authority_type == "carrier_published"  # passed in by the caller
    assert (
        c.jurisdiction_mode is None and c.jurisdictions == ()
    )  # Phase D decides, never the parser


def test_the_same_document_chunks_to_the_same_hashes() -> None:
    assert [c.chunk_hash for c in chunks(["A", "B"])] == [c.chunk_hash for c in chunks(["A", "B"])]


# ---- text that repeats on every page is kept once, not dropped --------------------------------


REPEATED = "BOP Available: AZ, CA, CO, TX, WA"


def repeating(pages: int, unique_on: dict[int, str] | None = None):  # type: ignore[no-untyped-def]
    from tests.unit.pdf_builders import word

    unique_on = unique_on or {}
    built = []
    for n in range(1, pages + 1):
        extra = [word(REPEATED, 40.0, 20.0, 300.0)]
        if n in unique_on:
            extra.append(word(unique_on[n], 40.0, 700.0, 300.0))
        marks = {(r, c): GREEN for r in range(2) for c in range(len(COLS))}
        built.append(page(n, Spec(["Row 1", "Row 2"], COLS, marks, extra_words=extra)))
    d = doc(*built)
    from core.chunking.document import boilerplate

    return chunk_document(d, analyse(d), CFG, boilerplate(d))


def test_a_header_repeated_on_every_page_is_kept_once_with_its_first_page() -> None:
    """Real: biBERK repeats "BOP Available: <29 states>" on all 15 pages. Dropping it as page
    furniture lost the only statement of where the product is sold."""
    holding = [c for c in repeating(4) if REPEATED in c.text]
    assert len(holding) == 1 and holding[0].page_start == 1 and holding[0].chunk_kind == "prose"


def test_repeated_text_is_one_chunk_however_many_pages_repeat_it() -> None:
    assert len([c for c in repeating(12) if REPEATED in c.text]) == 1


def test_text_that_appears_on_one_page_only_stays_with_its_own_page() -> None:
    cs = repeating(4, {2: "A note printed on page two only"})
    own = [c for c in cs if "page two only" in c.text]
    assert len(own) == 1 and own[0].page_start == 2 and REPEATED not in own[0].text


def test_the_repeated_chunk_is_stable_across_runs() -> None:
    assert [c.chunk_hash for c in repeating(4)] == [c.chunk_hash for c in repeating(4)]


def test_text_repeated_in_the_body_of_every_page_stays_on_each_page() -> None:
    """Real: QBE repeats the second half of its opening sentence on every page; as page furniture it
    was cut out of each page's sentence (parser plan F5). Only the page margins hold furniture."""
    from core.chunking.document import boilerplate
    from core.models.blocks import Page
    from tests.unit.pdf_builders import word

    pages = []
    for n, which in enumerate(("first", "second", "third"), start=1):
        words = [
            word(f"Opening words of the {which} page", 40.0, 100.0, 300.0),
            word("the same closing words on every page", 40.0, 114.0, 300.0),
            word(f"The last line of the {which} page", 40.0, 128.0, 300.0),
        ]
        pages.append(Page(n, 612.0, 792.0, tuple(words), (), ()))
    d = doc(*pages)
    cs = chunk_document(d, analyse(d), CFG, boilerplate(d))
    assert [c.page_start for c in cs if "the same closing words" in c.text] == [1, 2, 3]
    assert not any(c.display_path == "Repeated page text" for c in cs)


# ---- a chunk is cited to the page its own text is on ---------------------------------------------


def prose_doc(*page_texts: str):  # type: ignore[no-untyped-def]
    """Pages of plain sentences under ONE heading (no table anywhere), one sentence per line."""
    from core.models.blocks import Page
    from tests.unit.pdf_builders import word

    pages = []
    for n, text in enumerate(page_texts, start=1):
        words = [word("An Appetite Heading", 40.0, 40.0, 200.0, h=22.0)] if n == 1 else []
        words += [word(s, 40.0, 100.0 + 14 * i, 300.0) for i, s in enumerate(text.split("|"))]
        pages.append(Page(n, 612.0, 792.0, tuple(words), (), ()))
    d = doc(*pages)
    return chunk_document(d, analyse(d), CFG)


def test_text_on_page_two_is_cited_to_page_two_not_to_the_page_the_heading_was_on() -> None:
    """Real: a Hartford state guide's page-2 class list was cited as page 1, because one run of prose
    stayed open across the page break and took the page it began on."""
    cs = prose_doc("Cover sentence on page one.", "Beauty shops are written.|Florists are written.")
    by_text = {c.page_start: c.text for c in cs if c.chunk_kind == "prose"}
    assert "Cover sentence" in by_text[1] and "Beauty shops" not in by_text[1]
    assert "Beauty shops" in by_text[2] and "Florists are written" in by_text[2]


def test_no_prose_chunk_spans_a_page_break() -> None:
    cs = prose_doc("One.|Two.", "Three.|Four.", "Five.|Six.")
    texts = [c.text for c in cs if c.chunk_kind == "prose"]
    assert not any(
        a in t and b in t for t in texts for a, b in (("Two.", "Three."), ("Four.", "Five."))
    )
    assert sorted(c.page_start for c in cs if c.chunk_kind == "prose") == [1, 2, 3]


# ---- a heading beside its first item, on one line ------------------------------------------------


def two_column_doc():  # type: ignore[no-untyped-def]
    """A label column and a value column, as in a one-page key/value appetite sheet: the label is in a
    larger font and sits on the same line as the first value. Abstract words only."""
    from core.models.blocks import Page
    from tests.unit.pdf_builders import word

    words = [
        word("SECTION ONE", 40.0, 100.0, 120.0, h=16.6),
        word("First item", 220.0, 101.9, 150.0, h=12.8),
        word("Second item", 220.0, 112.9, 150.0, h=12.8),
        word("SECTION TWO", 40.0, 150.0, 120.0, h=16.6),
        word("Third item", 220.0, 151.9, 150.0, h=12.8),
        word("Fourth item", 220.0, 162.9, 150.0, h=12.8),
        word("Fifth item", 220.0, 173.9, 150.0, h=12.8),
    ]
    d = doc(Page(1, 612.0, 792.0, tuple(words), (), ()))
    return [c for c in chunk_document(d, analyse(d), CFG) if c.chunk_kind == "prose"]


def test_a_heading_line_keeps_only_the_heading_and_its_first_item_goes_to_the_text() -> None:
    """Real: in a two-column appetite sheet every first item was glued into the heading
    ("NOT IN SCOPE Individual Physicians") and was missing from the chunk's text, so the text read as a
    list with its first entry gone and the heading carried a class name."""
    by_heading = {c.display_path: c.text for c in two_column_doc()}
    assert by_heading == {
        "SECTION ONE": "First item Second item",
        "SECTION TWO": "Third item Fourth item Fifth item",
    }


def test_a_heading_alone_on_its_line_is_unchanged() -> None:
    cs = [
        c
        for c in prose_doc("Beauty shops are written.|Florists are written.|Bakeries are written.")
        if c.chunk_kind == "prose"
    ]
    assert [c.display_path for c in cs] == ["An Appetite Heading"]
