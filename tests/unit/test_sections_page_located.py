"""Page-text verification with locality for CLASSES (ADR 0055, B5; owner ruling 1, 2026-12-13).

A quarantined table chunk replaces the table's words, so a class printed in it is on no chunk. Such a
class may verify on the PAGE text, but only when `grid.place_labels` places it (printed exactly once,
as whole runs): that placement is the locality. Conditions and row conditions never verify on the
page. Fictitious words and codes only ("Class Q", "code-A"): pure unit tests, no fixture, no seed."""

from typing import Any

import pytest

from core.chunking import legend_schema
from core.chunking.read_page import PageRead
from core.chunking.sections_schema import SectionsReading
from core.enrichment import sections_rows, sections_types
from core.enrichment.read_document import ReadConfig, derive
from core.enrichment.reader_ingest import ReaderGiven, llm_read_silent
from core.enrichment.sections_rows import (
    NOT_IN_CHUNK,
    PAGE_LOCATED,
    Context,
    PageGeometry,
    page_context,
    rows_from_reading,
)
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import GLOBAL, CallScope
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
LINE = "Widget Line"
PLACEHOLDER = (
    "A table on page 1 could not be read reliably (x). No appetite is stated by this entry."
)
CTX = Context("carrier-A", ())


def _w(text: str, y: float, x: float = 10) -> Word:
    return Word(text, BBox(x, y, x + 80, y + 10))


GRID = (_w(LINE, 10), _w("Class Q", 30), _w("Class R", 50), _w("Must be five", 70))


def _page(*words: Word) -> Page:
    return Page(1, 600.0, 800.0, words or GRID, ())


def _chunk(text: str, quarantined: bool, n: int = 1) -> IncomingChunk:
    return IncomingChunk(
        f"h{n}", f"Document > Text|{n}", "Document > Text", "Document", 0, text, 6,
        "table_block" if quarantined else "prose", "carrier_published",
        jurisdiction_mode="unknown", page_start=1, is_quarantined=quarantined,
        quarantine_reason="unreadable_table: x" if quarantined else None,
    )  # fmt: skip


SWALLOWED = _chunk(PLACEHOLDER, True)
PROSE = _chunk("Some words about the program.", False, 2)
SECTION = {
    "line_of_business": LINE,
    "classes": [{"label": "Class Q"}, {"label": "Class R"}],
    "conditions": [{"text": "Must be five"}],
    "row_conditions": [{"class_label": "Class Q", "text": "Must be five"}],
}


def reading(*sections: dict[str, Any]) -> SectionsReading:
    return SectionsReading.model_validate({"sections": list(sections or [SECTION])})


def _rows(page: Page, chunks: list[IncomingChunk], at: IncomingChunk) -> Any:
    ctx = page_context(CTX, page, chunks)
    return rows_from_reading(reading(), at, {}, ctx, PageGeometry(page, 3.0))


def test_the_types_move_changes_no_behaviour() -> None:
    """B5 part 1 moved the types; sections_rows re-exports the SAME objects (the suite ran unchanged)."""
    for name in ("Context", "PageGeometry", "SectionDrafts", "SectionRow", "Unverified"):
        assert getattr(sections_rows, name) is getattr(sections_types, name)


def test_a_class_swallowed_by_a_quarantined_chunk_verifies_on_the_page_when_placed() -> None:
    out = _rows(_page(), [SWALLOWED, PROSE], SWALLOWED)
    assert [r.draft.class_label for r in out.rows] == ["Class Q", "Class R"]
    assert {r.lob_text for r in out.rows} == {LINE}
    assert out.page_located == ("Class Q", "Class R")
    assert [label for label, _ in out.classes] == ["Class Q", "Class R"]
    assert not [u for u in out.unverified if u.kind == "class"]
    assert out.wrapped == ()  # page-located is its own way, never the wrapped rule


def test_only_the_pages_first_quarantined_chunk_verifies_on_the_page() -> None:
    other = _rows(_page(), [SWALLOWED, PROSE], PROSE)
    assert other.rows == () and other.page_located == ()
    assert {(u.kind, u.reason) for u in other.unverified if u.kind == "class"} == {
        ("class", NOT_IN_CHUNK)
    }


def test_a_class_on_the_page_but_not_placed_stays_unverified() -> None:
    twice = _page(*GRID, _w("Class Q", 30, x=300))  # printed twice: no locality
    inside = _page(_w(LINE, 10), _w("Class Q and more", 30), _w("Class R", 50))  # not a whole run
    for page in (twice, inside):
        out = _rows(page, [SWALLOWED], SWALLOWED)
        assert "Class Q" not in {r.draft.class_label for r in out.rows}
        assert "Class Q" not in out.page_located
        assert ("class", "Class Q", NOT_IN_CHUNK) in {
            (u.kind, u.text, u.reason) for u in out.unverified
        }


def test_page_verification_needs_a_quarantined_chunk_on_the_page() -> None:
    out = _rows(_page(), [PROSE], PROSE)
    assert out.rows == () and out.page_located == ()


def test_a_class_printed_in_another_chunk_is_never_page_located() -> None:
    holder = _chunk("Class Q", False, 3)
    out = _rows(_page(), [SWALLOWED, holder], SWALLOWED)
    assert out.page_located == ("Class R",)  # Class Q is the holder chunk's to verify


def test_page_verification_never_applies_to_conditions() -> None:
    out = _rows(_page(), [SWALLOWED], SWALLOWED)
    assert out.conditions == () and out.row_conditions == ()
    kinds = {(u.kind, u.reason) for u in out.unverified}
    assert ("condition", NOT_IN_CHUNK) in kinds and ("row_condition", NOT_IN_CHUNK) in kinds


def _pairs() -> dict[int, Any]:
    legend = legend_schema.LegendReading.model_validate({"legend": []})
    return {1: (PageRead(reading(), None, "v"), PageRead(legend, None, "v"))}


def cfg() -> ReadConfig:
    return ReadConfig(SCOPE, "alias-test", CTX, row_tol=3.0, sections_version="sections-v4")


def test_derive_counts_classes_verified_on_page_once_per_page() -> None:
    doc = ParsedDocument((_page(),), "p", "1")
    read = derive(doc, _pairs(), [SWALLOWED, PROSE], cfg())
    assert read.counts["classes_verified_on_page"] == 2
    assert read.counts["unverified_class"] == 0  # the page rule: one chunk verified them
    assert read.counts["classes_wrapped"] == 0
    rows = [(c.chunk_hash, r.draft.class_label) for c, d in read.rows for r in d.rows]
    assert rows == [("h1", "Class Q"), ("h1", "Class R")]  # once, on the swallowing chunk


class Fake:
    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        if schema is SectionsReading:
            return reading()
        return schema.model_validate({"legend": []})


async def _no_render(pages: list[int]) -> dict[int, bytes]:
    return {}


async def _silent(chunks: list[IncomingChunk], codes: Any) -> Any:
    doc = ParsedDocument((_page(),), "p", "1")
    return await llm_read_silent(Fake(), doc, chunks, cfg(), ReaderGiven({}, codes, _no_render))  # type: ignore[arg-type]


async def test_a_page_verified_class_is_marked_in_provenance() -> None:
    """The only chunk on the page is the placeholder: the section chunk still gets the classes (text:
    verified spans only), and each row is marked page_located in its provenance."""
    out = await _silent([SWALLOWED], {(1, LINE): ("code-A",)})
    (sec,) = out.sections
    assert sec.text == f"{LINE}\nClass Q\nClass R"  # the conditions stay out: chunk-verified only
    assert [r.class_label for r in sec.appetite] == ["Class Q", "Class R"]
    assert {dict(r.reader)["verified_on"] for r in sec.appetite} == {PAGE_LOCATED}
    assert out.chunks == [SWALLOWED]  # the prose chunks come back as they went in


async def test_a_chunk_verified_class_carries_no_page_marker() -> None:
    held = _chunk(f"{LINE}\nClass Q\nClass R", False, 3)
    out = await _silent([SWALLOWED, held], {(1, LINE): ("code-A",)})
    (sec,) = out.sections
    assert all("verified_on" not in dict(r.reader) for r in sec.appetite)
