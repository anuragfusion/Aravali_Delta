"""Step 2: a printed status in the class's own row, and row conditions. The model never gives a level;
a level exists only through the table (here a tiny in-memory one with a fictitious carrier and word).
Abstract words only (CLAUDE.md s.8)."""

import pytest

from core.chunking.sections_schema import SectionsReading
from core.enrichment.level_words import LevelRow
from core.enrichment.sections_rows import Context, PageGeometry, rows_from_reading
from core.models.blocks import BBox, Page, Word
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
CTX = Context(carrier="carrier-a", lobs=("GL",))
STATUS_TABLE = {("carrier-a", "status-1"): LevelRow("restricted", 0.8, "a page")}
HEADING_TABLE = {(None, "heading one"): LevelRow("target", 0.9, "a page")}
TEXT = "Heading One\nclass-A status-1\nclass-B\nmust have five years\n* class-C"


def chunk(text: str = TEXT) -> IncomingChunk:
    return IncomingChunk("h", "s", "p", "d", 0, text, 1, "prose", "carrier_published", page_start=2)


def w(text: str, x: float, y: float) -> Word:
    return Word(text, BBox(x, y - 4, x + 20, y + 4))


PAGE = Page(
    2,
    600.0,
    800.0,
    (w("class-A", 10, 100), w("status-1", 200, 100), w("class-B", 10, 130), w("class-C", 10, 160)),
    (),
)
GEO = PageGeometry(PAGE, 3.0)


def reading(
    classes: list[dict], row_conditions: list[dict] | None = None, heading: str | None = None
):
    sec = {"heading": heading, "classes": classes, "row_conditions": row_conditions or []}
    return SectionsReading.model_validate({"sections": [sec]})


def cls(label: str, status: str | None = None) -> dict:
    return {"label": label, "printed_status": status}


def test_a_status_in_the_class_row_resolves_through_the_table() -> None:
    out = rows_from_reading(reading([cls("class-A", "status-1")]), chunk(), STATUS_TABLE, CTX, GEO)
    (r,) = out.rows
    assert (r.draft.appetite, r.level_source, r.review_reason) == ("restricted", "status", None)
    assert out.unverified == () and out.needs_review


def test_a_status_outside_the_class_row_is_unverified_and_unknown() -> None:
    out = rows_from_reading(reading([cls("class-B", "status-1")]), chunk(), STATUS_TABLE, CTX, GEO)
    (r,) = out.rows
    assert (r.draft.appetite, r.level_source) == ("unknown", None)
    assert [(u.kind, u.reason) for u in out.unverified] == [("status", "status_not_in_row")]
    assert out.counts()["statuses_unverified"] == 1


@pytest.mark.parametrize("geo", [None, PageGeometry(PAGE, None)])
def test_a_missing_page_or_tolerance_is_never_read_as_in_row(geo: PageGeometry | None) -> None:
    out = rows_from_reading(reading([cls("class-A", "status-1")]), chunk(), STATUS_TABLE, CTX, geo)
    assert out.rows[0].draft.appetite == "unknown"
    assert [(u.kind, u.reason) for u in out.unverified] == [("status", "status_not_in_row")]


def test_a_status_not_on_the_chunk_is_unverified() -> None:
    out = rows_from_reading(reading([cls("class-A", "status-9")]), chunk(), STATUS_TABLE, CTX, GEO)
    assert [(u.kind, u.reason) for u in out.unverified] == [("status", "not_in_chunk")]
    assert out.rows[0].draft.appetite == "unknown"


def test_a_row_condition_for_a_class_not_in_the_section_is_unverified() -> None:
    rc = [{"class_label": "class-Z", "text": "must have five years"}]
    out = rows_from_reading(reading([cls("class-A")], rc), chunk(), {}, CTX, GEO)
    assert out.row_conditions == ()
    assert [(u.kind, u.reason) for u in out.unverified] == [
        ("row_condition", "class_label_not_in_section")
    ]


def test_a_row_condition_not_in_the_chunk_is_unverified() -> None:
    rc = [{"class_label": "class-A", "text": "must be insured"}]
    out = rows_from_reading(reading([cls("class-A")], rc), chunk(), {}, CTX, GEO)
    assert out.row_conditions == ()
    assert [(u.kind, u.reason) for u in out.unverified] == [("row_condition", "not_in_chunk")]
    assert out.counts()["row_conditions_unverified"] == 1


def test_a_verified_row_condition_is_kept_with_its_class_and_heading() -> None:
    rc = [{"class_label": "CLASS-A", "text": "must have five years"}]
    out = rows_from_reading(reading([cls("class-A")], rc, "Heading One"), chunk(), {}, CTX, GEO)
    (c,) = out.row_conditions
    assert (c.class_label, c.text, c.heading) == ("CLASS-A", "must have five years", "Heading One")
    assert out.headings == ("Heading One",) and out.counts()["row_conditions_verified"] == 1


def test_an_unconfirmed_level_never_reaches_a_row() -> None:
    sec = [cls("class-A", "status-1"), cls("class-B"), cls("class-C", "*")]
    out = rows_from_reading(reading(sec, heading="Heading One"), chunk(), {}, CTX, GEO)
    assert {r.draft.appetite for r in out.rows} == {"unknown"}
    assert {r.level_source for r in out.rows} == {None}


def test_a_status_inside_the_label_itself_does_not_count() -> None:
    p = Page(2, 600.0, 800.0, (w("class-A", 10, 100), w("status-1", 40, 100)), ())
    out = rows_from_reading(
        reading([cls("class-A status-1", "status-1")]),
        chunk(),
        STATUS_TABLE,
        CTX,
        PageGeometry(p, 3.0),
    )
    assert out.rows[0].draft.appetite == "unknown"
    assert [u.reason for u in out.unverified] == ["status_not_in_row"]


def test_a_symbol_status_is_matched_without_normalising_it_away() -> None:
    p = Page(2, 600.0, 800.0, (w("class-C", 10, 160), w("*", 200, 160), w("class-A", 10, 100)), ())
    geo = PageGeometry(p, 3.0)
    out = rows_from_reading(reading([cls("class-C", "*")]), chunk(), {}, CTX, geo)
    assert out.unverified == ()  # on the chunk and in the row as the raw symbol
    out = rows_from_reading(reading([cls("class-A", "*")]), chunk(), {}, CTX, geo)
    assert [u.reason for u in out.unverified] == [
        "status_not_in_row"
    ]  # the "*" is on the page, not in class-A's row


def test_a_status_that_maps_beats_the_heading_and_records_level_source() -> None:
    table = HEADING_TABLE | STATUS_TABLE
    out = rows_from_reading(
        reading([cls("class-A", "status-1"), cls("class-B")], heading="Heading One"),
        chunk(),
        table,
        CTX,
        GEO,
    )
    a, b = out.rows
    assert (a.draft.appetite, a.level_source) == ("restricted", "status")
    assert (b.draft.appetite, b.level_source) == ("target", "heading")
