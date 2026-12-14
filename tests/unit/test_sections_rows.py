"""Sections reading -> appetite row drafts, in code (owner plan 2026-12-10, Day 2). The model names; three
gates decide what stands, all deterministic: (1) a class or condition must be on the chunk's own text,
compared after the normalisation the hashes see; (2) the level comes from the heading through the
table, never from the model; (3) the reader's version is part of what a re-enrich keys on. No model is
called: the readings here are fixtures. Abstract words only (CLAUDE.md s.8)."""

import pytest
from pydantic import ValidationError

from core.chunking.sections_schema import SYSTEM, SectionsReading
from core.enrichment.level_words import NO_HEADING, UNMAPPED, LevelRow
from core.enrichment.reader_version import reader_version
from core.enrichment.sections_rows import (
    HEADING_NOT_ABOVE_CLASSES,
    HEADING_NOT_IN_CHUNK,
    NO_LINE,
    Context,
    PageGeometry,
    rows_from_reading,
)
from core.models.blocks import BBox, Page, Word
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
TABLE = {(None, "heading one"): LevelRow("target", 0.9, "a page")}
CTX = Context(carrier="carrier-a", lobs=("GL",))
TEXT = "Heading One\nClass A\nClass B\nMust have five years in business\nHeading Two\nClass C"


def chunk(text: str = TEXT, page: int | None = 3) -> IncomingChunk:
    return IncomingChunk(
        "h", "s", "p", "d", 0, text, 1, "prose", "carrier_published", page_start=page
    )


def reading(*sections: dict, uncertain: list | None = None) -> SectionsReading:
    return SectionsReading.model_validate(
        {"sections": list(sections), "uncertain": uncertain or []}
    )


def sec(heading: str | None, classes: list[str], conditions: list[str] | None = None) -> dict:
    return {
        "heading": heading,
        "classes": [{"label": c} for c in classes],
        "conditions": [{"text": t} for t in conditions or []],
    }


def test_a_class_on_the_chunk_under_a_mapped_heading_is_a_review_row_with_the_tables_level() -> (
    None
):
    out = rows_from_reading(
        reading(sec("Heading One", ["Class A", "Class B"])), chunk(), TABLE, CTX, None
    )
    assert [(r.draft.class_label, r.draft.appetite, r.draft.lob_code) for r in out.rows] == [
        ("Class A", "target", "GL"),
        ("Class B", "target", "GL"),
    ]
    r = out.rows[0]
    assert (r.draft.confidence, r.draft.page, r.draft.raw_label) == (0.9, 3, "Heading One")
    assert r.review_reason is None and out.needs_review  # a row from this reader is always reviewed


def test_a_span_not_in_the_chunk_makes_no_row_and_goes_to_review() -> None:
    out = rows_from_reading(
        reading(sec("Heading One", ["Class A", "Class Z"])), chunk(), TABLE, CTX, None
    )
    assert [r.draft.class_label for r in out.rows] == ["Class A"]
    assert [(u.kind, u.text) for u in out.unverified] == [("class", "Class Z")]
    assert out.counts()["classes_unverified"] == 1


def test_a_condition_not_in_the_chunk_is_dropped_and_counted() -> None:
    cond = ["Must have five years in business", "Subject to underwriting review"]
    out = rows_from_reading(
        reading(sec("Heading One", ["Class A"], cond)), chunk(), TABLE, CTX, None
    )
    assert [c.text for c in out.conditions] == ["Must have five years in business"]
    assert [(u.kind, u.text) for u in out.unverified] == [
        ("condition", "Subject to underwriting review")
    ]
    assert (out.counts()["conditions_verified"], out.counts()["conditions_unverified"]) == (1, 1)


@pytest.mark.parametrize("key", ["tenant_id", "authority_type", "scope", "state", "level"])
def test_a_model_cannot_set_tenant_authority_or_state(key: str) -> None:
    with pytest.raises(ValidationError):  # the reply never becomes a reading, so never a row
        SectionsReading.model_validate({"sections": [sec("Heading One", ["Class A"]) | {key: "x"}]})
    row = rows_from_reading(
        reading(sec("Heading One", ["Class A"])), chunk(), TABLE, CTX, None
    ).rows[0]
    assert not any(hasattr(row.draft, f) for f in ("tenant_id", "authority_type", "scope", "state"))


def test_an_unmapped_heading_gives_an_unknown_row_with_its_reason() -> None:
    out = rows_from_reading(reading(sec("Heading Two", ["Class C"])), chunk(), TABLE, CTX, None)
    (r,) = out.rows
    assert (r.draft.appetite, r.review_reason, r.draft.raw_label) == (
        "unknown",
        UNMAPPED,
        "Heading Two",
    )


def test_a_null_heading_still_makes_a_row_with_level_unknown_and_its_own_reason() -> None:
    out = rows_from_reading(reading(sec(None, ["Class A"])), chunk(), TABLE, CTX, None)
    (r,) = out.rows  # no heading is "level not known", never "not a class"
    assert (r.draft.class_label, r.draft.appetite, r.review_reason) == (
        "Class A",
        "unknown",
        NO_HEADING,
    )
    assert r.draft.raw_label == ""


def test_a_heading_the_chunk_does_not_print_is_not_a_level_word() -> None:
    out = rows_from_reading(
        reading(sec("Heading One Invented", ["Class A"])), chunk(), TABLE, CTX, None
    )
    (r,) = out.rows
    assert (r.draft.appetite, r.review_reason) == ("unknown", HEADING_NOT_IN_CHUNK)
    assert [(u.kind, u.text) for u in out.unverified] == [("heading", "Heading One Invented")]


def test_an_empty_page_makes_no_rows() -> None:
    out = rows_from_reading(reading(), chunk(), TABLE, CTX, None)
    assert out.rows == () and out.unverified == () and out.conditions == ()
    assert rows_from_reading(reading(sec("Heading One", [])), chunk(), TABLE, CTX, None).rows == ()


def test_uncertain_is_stored_never_dropped() -> None:
    u = [{"text": "Class Q", "why": "cut off"}, {"text": "Class R", "why": ""}]
    out = rows_from_reading(
        reading(sec("Heading One", ["Class A"]), uncertain=u), chunk(), TABLE, CTX, None
    )
    assert [(x.text, x.why) for x in out.uncertain] == [("Class Q", "cut off"), ("Class R", "")]
    assert out.counts()["uncertain"] == 2


@pytest.mark.parametrize(
    "page_text",
    [
        "Class\nA",  # a line break inside the name
        "Class   A",  # collapsed whitespace
        "Cl-\nass A",  # a hyphen join at a line end
        "CLASS A,",  # case and punctuation
    ],
)
def test_a_wrapped_name_verifies_after_normalization(page_text: str) -> None:
    out = rows_from_reading(reading(sec(None, ["Class A"])), chunk(page_text), TABLE, CTX, None)
    assert [r.draft.class_label for r in out.rows] == ["Class A"] and out.unverified == ()


def test_a_name_with_a_real_hyphen_verifies_either_way_it_wraps() -> None:
    for page_text in ("Pre-\nfabricated Metal", "Prefabricated Metal", "Pre-fabricated Metal"):
        for label in ("Pre-fabricated Metal", "Prefabricated Metal"):
            out = rows_from_reading(reading(sec(None, [label])), chunk(page_text), TABLE, CTX, None)
            assert len(out.rows) == 1, (page_text, label)


def test_a_label_that_is_part_of_a_longer_word_does_not_verify() -> None:
    out = rows_from_reading(
        reading(sec(None, ["Class"])), chunk("Classification A"), TABLE, CTX, None
    )
    assert out.rows == () and out.counts()["classes_unverified"] == 1


def test_no_line_of_business_means_no_row_and_it_is_said() -> None:
    out = rows_from_reading(
        reading(sec("Heading One", ["Class A"])),
        chunk(),
        TABLE,
        Context(carrier="carrier-a", lobs=()),
        None,
    )
    assert out.rows == () and [(u.kind, u.reason) for u in out.unverified] == [("class", NO_LINE)]


def test_every_line_of_a_class_gets_its_row() -> None:
    ctx = Context(carrier=None, lobs=("GL", "BOP"))
    out = rows_from_reading(reading(sec("Heading One", ["Class A"])), chunk(), TABLE, ctx, None)
    assert [r.draft.lob_code for r in out.rows] == ["GL", "BOP"]


def test_blank_entries_dropped_by_the_schema_are_carried_into_the_count() -> None:
    raw = reading(sec("Heading One", ["Class A", "  "], [""]))
    out = rows_from_reading(raw, chunk(), TABLE, CTX, None)
    assert len(out.rows) == 1 and out.counts()["dropped_blank"] == 2


def test_a_chunk_with_no_page_is_refused_loudly_not_cited_as_page_zero() -> None:
    with pytest.raises(ValueError, match="page"):
        rows_from_reading(reading(sec(None, ["Class A"])), chunk(page=None), TABLE, CTX, None)


def test_changing_the_prompt_or_the_model_alias_changes_the_reader_version() -> None:
    v = reader_version(SYSTEM, "alias-a")
    assert v == reader_version(SYSTEM, "alias-a")
    assert v != reader_version(SYSTEM + " ", "alias-a") and v != reader_version(SYSTEM, "alias-b")
    assert v.startswith("r") and "alias" not in v  # a hash: nothing readable, nothing to leak


# Heading on the PAGE, not on the chunk (the chunker removes a detected heading from chunk text).
BODY = "Class A\nClass B"
PAGE_TEXT = "Heading One\n" + BODY


def _w(text: str, y: float) -> Word:
    return Word(text, BBox(10, y - 4, 60, y + 4))


def _geo(*words: Word, tol: float | None = None) -> PageGeometry:
    return PageGeometry(Page(3, 600.0, 800.0, tuple(words), ()), tol)


def _page_heading(geo: PageGeometry | None, page_text: str = PAGE_TEXT, classes=("Class A",)):
    ctx = Context("carrier-a", ("GL",), page_text)
    return rows_from_reading(
        reading(sec("Heading One", list(classes))), chunk(BODY), TABLE, ctx, geo
    )


ABOVE = (_w("Heading", 50), _w("One", 50), _w("Class", 90), _w("A", 90))


def test_a_heading_on_the_page_not_the_chunk_and_above_its_classes_is_a_level_word() -> None:
    out = _page_heading(_geo(*ABOVE))
    (r,) = out.rows
    assert (r.draft.appetite, r.review_reason, r.heading) == ("target", None, "Heading One")
    assert out.unverified == () and out.headings == ("Heading One",)


def test_a_heading_on_the_page_below_a_class_is_not_a_level_word() -> None:
    below = (_w("Class", 50), _w("A", 50), _w("Heading", 90), _w("One", 90))
    out = _page_heading(_geo(*below))
    (r,) = out.rows
    assert (r.draft.appetite, r.review_reason) == ("unknown", HEADING_NOT_ABOVE_CLASSES)
    assert [(u.kind, u.reason) for u in out.unverified] == [("heading", HEADING_NOT_ABOVE_CLASSES)]


def test_a_heading_on_the_page_with_no_geometry_stays_unverified() -> None:
    out = _page_heading(None)
    (r,) = out.rows
    assert (r.draft.appetite, r.review_reason) == ("unknown", HEADING_NOT_IN_CHUNK)


def test_a_heading_on_the_page_for_a_section_with_no_classes_is_not_proven() -> None:
    out = _page_heading(_geo(*ABOVE), classes=())
    assert out.rows == () and out.headings == ()
    assert [(u.kind, u.reason) for u in out.unverified] == [("heading", HEADING_NOT_ABOVE_CLASSES)]


def test_a_heading_printed_nowhere_is_still_heading_not_in_chunk() -> None:
    out = _page_heading(_geo(*ABOVE), page_text=BODY)
    (r,) = out.rows
    assert r.review_reason == HEADING_NOT_IN_CHUNK
    assert [(u.kind, u.reason) for u in out.unverified] == [("heading", "not_in_chunk")]


def test_a_status_is_never_in_row_when_the_row_tolerance_is_none() -> None:
    # geometry is now always built; row_tol None must still fail closed for a status
    ctx = Context("carrier-a", ("GL",), PAGE_TEXT)
    rd = reading(
        {
            "heading": None,
            "classes": [{"label": "Class A", "printed_status": "Yes"}],
            "conditions": [],
        }
    )
    ch = chunk("Class A Yes")
    geo = _geo(_w("Class", 90), _w("A", 90), _w("Yes", 90), tol=None)
    out = rows_from_reading(rd, ch, TABLE, ctx, geo)
    assert [(u.kind, u.reason) for u in out.unverified] == [("status", "status_not_in_row")]


# A label that wraps over two lines under a marked item, other words between: only geometry proves it.
WRAPPED = "alpha beta gamma"


def _run(text: str, y: float) -> Word:
    return Word(text, BBox(10, y - 5, 10 + 6 * len(text), y + 5))


def _wrap_page() -> Page:
    words = (_run("• alpha beta", 100), _run("gamma", 112), _run("• delta", 124))
    return Page(3, 600.0, 800.0, words, ())


def _wrapped(text: str, geo: PageGeometry | None):
    return rows_from_reading(reading(sec(None, [WRAPPED])), chunk(text), TABLE, CTX, geo)


def test_a_wrapped_class_on_the_page_and_in_one_chunk_is_verified() -> None:
    from core.config.settings import WrapGeometry

    out = _wrapped("alpha beta other gamma", PageGeometry(_wrap_page(), None, WrapGeometry()))
    assert [r.draft.class_label for r in out.rows] == [WRAPPED] and out.unverified == ()
    assert out.wrapped == (f"class:{WRAPPED}",)


def test_a_wrapped_class_split_across_chunks_is_label_split_across_chunks() -> None:
    from core.config.settings import WrapGeometry

    out = _wrapped("alpha beta", PageGeometry(_wrap_page(), None, WrapGeometry()))
    assert out.rows == () and out.wrapped == ()
    assert [(u.kind, u.reason) for u in out.unverified] == [("class", "label_split_across_chunks")]


def test_a_wrapped_class_with_no_geometry_stays_not_in_chunk() -> None:
    out = _wrapped("alpha beta other gamma", None)
    assert out.rows == () and [u.reason for u in out.unverified] == ["not_in_chunk"]


def test_a_wrapped_class_with_wrap_off_stays_not_in_chunk() -> None:
    out = _wrapped("alpha beta other gamma", PageGeometry(_wrap_page(), None))
    assert out.rows == () and [u.reason for u in out.unverified] == ["not_in_chunk"]


def test_a_wrapped_class_with_no_printed_line_is_still_counted_as_wrapped() -> None:
    from core.config.settings import WrapGeometry

    no_line = Context(None, ())
    geo = PageGeometry(_wrap_page(), None, WrapGeometry())
    out = rows_from_reading(
        reading(sec(None, [WRAPPED])), chunk("alpha beta other gamma"), TABLE, no_line, geo
    )
    assert out.rows == () and [u.reason for u in out.unverified] == [NO_LINE]
    assert out.wrapped == (f"class:{WRAPPED}",)


# Step 3 (ADR 0055): the heading's locality uses only the section's VERIFIED classes.
VBODY = "class-1\nclass-2"
VPAGE = "Heading-A\n" + VBODY


def _verified_only(heading_y: float, classes: tuple[str, ...]):
    words = (_w("Heading-A", heading_y), _w("class-1", 90), _w("class-2", 130))
    ctx = Context("carrier-a", ("GL",), VPAGE)
    sec_ = sec("Heading-A", list(classes))
    return rows_from_reading(reading(sec_), chunk(VBODY), TABLE, ctx, _geo(*words))


def test_an_unprinted_class_does_not_cost_the_verified_classes_their_heading() -> None:
    out = _verified_only(50, ("class-1", "class-2", "class-3"))
    assert [(r.draft.class_label, r.heading) for r in out.rows] == [
        ("class-1", "Heading-A"),
        ("class-2", "Heading-A"),
    ]
    assert out.headings == ("Heading-A",)
    assert [(u.kind, u.text) for u in out.unverified] == [("class", "class-3")]


def test_a_heading_below_every_verified_class_is_still_not_above_them() -> None:
    out = _verified_only(170, ("class-1", "class-2", "class-3"))
    assert {r.heading for r in out.rows} == {None} and out.headings == ()
    assert ("heading", HEADING_NOT_ABOVE_CLASSES) in [(u.kind, u.reason) for u in out.unverified]


def test_a_heading_with_no_verified_class_is_not_proven() -> None:
    out = _verified_only(50, ("class-3",))
    assert out.rows == () and out.headings == ()
    assert ("heading", HEADING_NOT_ABOVE_CLASSES) in [(u.kind, u.reason) for u in out.unverified]
