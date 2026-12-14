"""One heading decision per section per PAGE (ADR 0055 Step 3). The heading is proven on the page's
geometry, so every chunk of the page uses one verdict: the section's labels that ANY chunk of the page
verifies, all of which the heading must sit above (heading_above, unchanged). Then a class verified in
two chunks gets identical rows, which reader_ingest._verified merges. Fictitious ids (CLAUDE.md s.8)."""

import pytest

from core.chunking.sections_schema import SectionsReading
from core.enrichment.level_words import LevelRow
from core.enrichment.reader_ingest import _verified
from core.enrichment.sections_rows import (
    HEADING_NOT_ABOVE_CLASSES,
    Context,
    PageGeometry,
    page_context,
    rows_from_reading,
)
from core.models.blocks import BBox, Page, Word
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
TABLE = {(None, "heading a"): LevelRow("target", 0.9, "a page")}


def _chunk(text: str) -> IncomingChunk:
    return IncomingChunk("h", "s", "p", "d", 0, text, 1, "prose", "carrier_published", page_start=3)


def _w(text: str, y: float) -> Word:
    return Word(text, BBox(10, y - 4, 60, y + 4))


def _run(texts: tuple[str, ...], ys: dict[str, float], classes: list[str]):
    """Every chunk's drafts for one section on one page, and what _verified merges them into."""
    page = Page(3, 600.0, 800.0, tuple(_w(t, y) for t, y in ys.items()), ())
    chunks = [_chunk(t) for t in texts]
    ctx = page_context(Context("carrier-a", ("GL",)), page, chunks)
    sec = {"heading": "Heading-A", "classes": [{"label": c} for c in classes], "conditions": []}
    reading = SectionsReading.model_validate({"sections": [sec], "uncertain": []})
    geo = PageGeometry(page, None)
    drafts = [rows_from_reading(reading, c, TABLE, ctx, geo) for c in chunks]
    return drafts, _verified(reading.sections[0], drafts)


def test_a_class_verified_in_two_chunks_under_a_provable_heading_has_one_row_with_it() -> None:
    ys = {"Heading-A": 50, "class-1": 90, "class-2": 130}
    drafts, v = _run(("class-1\nclass-2", "class-1"), ys, ["class-1", "class-2"])
    assert {r.heading for d in drafts for r in d.rows} == {"Heading-A"}
    assert [r.draft.class_label for r in v.rows] == ["class-1", "class-2"]
    assert v.heading == "Heading-A"


def test_a_heading_one_chunk_proves_but_the_page_does_not_gives_no_twin_rows() -> None:
    # class-2 (verified by chunk A only) is printed ABOVE the heading: the page does not prove it,
    # though chunk B's labels alone (class-1) would.
    ys = {"class-2": 50, "Heading-A": 90, "class-1": 130}
    drafts, v = _run(("class-1\nclass-2", "class-1"), ys, ["class-1", "class-2"])
    assert {r.heading for d in drafts for r in d.rows} == {None}
    assert [r.draft.class_label for r in v.rows] == ["class-1", "class-2"]
    assert v.heading is None
    assert all(r.review_reason == HEADING_NOT_ABOVE_CLASSES for r in v.rows)


@pytest.mark.parametrize(("heading_y", "proven"), [(50, True), (170, False)])
def test_a_heading_proven_through_one_chunks_labels_must_sit_above_them(
    heading_y: float, proven: bool
) -> None:
    ys = {"Heading-A": heading_y, "class-1": 90, "class-2": 130}
    _, v = _run(("class-1\nclass-2", "no class here"), ys, ["class-1", "class-2"])
    assert [r.draft.class_label for r in v.rows] == ["class-1", "class-2"]
    assert {r.heading for r in v.rows} == ({"Heading-A"} if proven else {None})
