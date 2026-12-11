"""Counts for one page read with sections-v2 + legend-v1. Fictitious words only; no model."""

import dataclasses

import pytest

from core.chunking.legend_schema import LegendReading, ReadLegendEntry
from core.chunking.read_page import PageRead
from core.chunking.sections_schema import ReadClass, ReadSection, SectionsReading
from core.chunking.sections_score import SectionsScore, score_sections
from tests.unit.pdf_builders import text_page

pytestmark = pytest.mark.unit
PAGE = text_page(1, ["Class A", "Class B"], ["Column A"], {})


def sec(reading: SectionsReading | None, failure: str | None = None) -> PageRead[SectionsReading]:
    return PageRead(reading, failure, "sections-v2")


def leg(
    reading: LegendReading | None = None, failure: str | None = None
) -> PageRead[LegendReading]:
    return PageRead(reading if reading or failure else LegendReading(), failure, "legend-v1")


def test_a_class_not_on_the_page_is_named_but_not_verified() -> None:
    r = SectionsReading(
        sections=[ReadSection(classes=[ReadClass(label="Class A"), ReadClass(label="Class Z")])]
    )
    s = score_sections(sec(r), leg(), PAGE)
    assert (s.classes_named, s.classes_verified) == (2, 1)


def test_a_null_heading_is_counted_not_hidden() -> None:
    r = SectionsReading(sections=[ReadSection(heading=None), ReadSection(heading="Class B")])
    s = score_sections(sec(r), leg(), PAGE)
    assert (s.headings_null, s.headings_verified) == (1, 1)


def test_a_status_not_on_the_page_is_counted_unverified() -> None:
    cs = [
        ReadClass(label="Class A", printed_status="Column A"),
        ReadClass(label="Class B", printed_status="Nowhere"),
    ]
    s = score_sections(sec(SectionsReading(sections=[ReadSection(classes=cs)])), leg(), PAGE)
    assert (s.statuses_named, s.statuses_verified) == (2, 1)


def test_a_legend_entry_whose_evidence_is_not_on_the_page_is_not_verified() -> None:
    entries = [
        ReadLegendEntry(mark="x", wording="Class A", evidence="Class A"),
        ReadLegendEntry(mark="y", wording="Meaning", evidence="Meaning not printed"),
    ]
    s = score_sections(sec(SectionsReading()), leg(LegendReading(legend=entries)), PAGE)
    assert (s.legend_entries, s.legend_entries_verified) == (2, 1)


def test_an_unread_page_scores_unread_with_its_reason_and_no_counts_of_zero_pretending_to_be_a_read() -> (
    None
):
    s = score_sections(sec(None, "truncated"), leg(None, "gateway"), PAGE)
    assert s.unread and "truncated" in str(s.failure) and "gateway" in str(s.failure)
    assert s.classes_named is None and s.legend_entries is None


def test_the_score_has_no_single_quality_number() -> None:
    names = {f.name for f in dataclasses.fields(SectionsScore)}
    assert not {n for n in names if any(w in n for w in ("score", "quality", "rank", "total"))}


def test_the_names_are_kept_with_their_heading_and_whether_the_page_prints_them() -> None:
    from core.chunking.sections_schema import ReadRowCondition
    from core.chunking.sections_score import reading_names

    r = SectionsReading(
        sections=[
            ReadSection(
                heading="Column A",
                classes=[ReadClass(label="Class A"), ReadClass(label="Class Z")],
                row_conditions=[ReadRowCondition(class_label="Class A", text="Class B")],
            )
        ]
    )
    assert reading_names(sec(r), PAGE) == {
        "classes": [
            {"label": "Class A", "heading": "Column A", "verified": True},
            {"label": "Class Z", "heading": "Column A", "verified": False},
        ],
        "headings": [{"text": "Column A", "verified": True}],
        "row_conditions": [{"class_label": "Class A", "text": "Class B", "verified": True}],
    }


def test_an_unread_page_has_no_names_never_an_empty_list() -> None:
    from core.chunking.sections_score import reading_names

    assert reading_names(sec(None, "off_schema"), PAGE) is None
