"""Legend candidates verified on the page, in code (ADR 0038 addendum f). Obviously fictitious text."""

import dataclasses

import pytest

from core.chunking.legend_schema import LegendReading
from core.enrichment.legend_candidates import (
    LegendCandidate,
    candidates_from_reading,
    heading_candidates,
)
from core.enrichment.sections_rows import SectionDrafts

pytestmark = pytest.mark.unit
PAGE = "Legend:\n* = status-1\nGreen = status-2\nclass-A heading-one"


def reading(*entries: tuple[str | None, str, str]) -> LegendReading:
    return LegendReading.model_validate(
        {"legend": [{"mark": m, "wording": w, "evidence": e} for m, w, e in entries]}
    )


def test_evidence_not_on_the_page_makes_no_entry() -> None:
    d = candidates_from_reading(reading(("*", "status-9", "* = status-9")), PAGE, 3)
    assert d.entries == () and d.unverified[0].reason == "evidence_not_on_page"


def test_wording_not_inside_its_evidence_makes_no_entry() -> None:
    d = candidates_from_reading(reading(("*", "status-2", "* = status-1")), PAGE, 3)
    assert d.entries == () and d.unverified[0].reason == "wording_not_in_evidence"


def test_a_mark_described_from_the_image_is_a_hint() -> None:
    d = candidates_from_reading(
        reading(("green square swatch", "status-2", "Green = status-2")), PAGE, 3
    )
    assert d.entries[0].mark_is_hint is True and d.entries[0].page == 3
    assert d.entries[0].kind == "legend"


def test_a_symbol_mark_that_is_in_the_evidence_is_not_a_hint() -> None:
    d = candidates_from_reading(
        reading(
            ("*", "status-1", "* = status-1"),
            ("Green", "status-2", "Green = status-2"),
            (None, "status-1", "* = status-1"),
        ),
        PAGE,
        1,
    )
    assert [e.mark_is_hint for e in d.entries] == [False, False, False]
    assert d.counts()["entries"] == 3


def test_heading_entries_come_only_from_verified_headings() -> None:
    drafts = SectionDrafts(headings=("heading-one",))
    got = heading_candidates(drafts, 2)
    assert got == (LegendCandidate(2, "heading", None, False, "heading-one", "heading-one"),)
    assert heading_candidates(SectionDrafts(), 2) == ()


def test_a_legend_candidate_has_no_level_field() -> None:
    names = {f.name for f in dataclasses.fields(LegendCandidate)}
    assert not {"level", "suggested_level"} & names


def test_a_symbol_in_the_evidence_but_not_on_the_page_is_a_hint() -> None:
    """The model can read a drawn mark off the image and put it in its evidence line: the evidence
    still passes (symbols are not compared), but the mark is not a text glyph of the page."""
    page = "Key: status-2"
    d = candidates_from_reading(reading(("◐", "status-2", "Key: ◐ status-2")), page, 1)
    assert [e.mark_is_hint for e in d.entries] == [True]


def test_a_symbol_that_is_on_the_page_and_in_the_evidence_is_not_a_hint() -> None:
    page = "Key: ◐ status-2"
    d = candidates_from_reading(reading(("◐", "status-2", "Key: ◐ status-2")), page, 1)
    assert d.entries[0].mark_is_hint is False
