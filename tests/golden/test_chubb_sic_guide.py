"""Chubb's Small Business Appetite Guide (December 11, 2023; the SCI portal's appetiteguide.pdf), read
from the real file (ADR 0061).

The page: "Industry Segment | Marketplace Class Description | SIC Code | 12 lines", the segment printed
on every row, one SIC code per row (two rows hold two in brackets), a one-line legend "Preferred,
Eligible, Limited Eligibility, Ineligible" where Limited Eligibility is a red ring and Ineligible a red
dot, and every table mark a dot. Pages 1 and 2 compared cell by cell with the rendered page on
2026-12-14 (P Preferred, E Eligible, I Ineligible, in the order of the guide's columns).
"""

from collections import Counter

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.pipeline import read_pdf
from tests.golden.test_real_guides import sample

pytestmark = pytest.mark.golden
GUIDE = "chubb-sci-small-business-appetite-guide-2023.pdf"
SHORT = {"Preferred": "P", "Eligible": "E", "Ineligible": "I", "Limited Eligibility": "L"}
BY_EYE = {
    (1, 0): ("Advanced Manufacturing - Aeronautical Parts", "Advanced Tech Manufacturing", "3721", "IPPPPIPIEIII"),
    (1, 1): ("Consultant - Solar Energy", "Clean Tech Manufacturing", "8711", "PPPPPIPEPPPP"),
    (2, 0): ("Club - Historical Society", "Clubs/Associations", "8699", "PPPPIIPIEPPI"),
    (2, 3): ("Club-Civil/Social", "Clubs/Associations", "8641", "PPPPIIEIEPPI"),
    (2, 4): ("Club-Classic Auto -No Owned or Rented Building", "Clubs/Associations", "8699", "PPPPIIPIPPII"),
    (2, 6): ("Foundation - Charitable", "Clubs/Associations", "6732", "PPPPIIEIPPPP"),
}  # fmt: skip


@pytest.fixture(scope="module")
def guide():  # type: ignore[no-untyped-def]
    return read_pdf(sample(GUIDE))


def test_the_one_line_legend_gives_each_swatch_its_own_word_and_red_its_two(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    swatches = {(e.colour, e.label, e.hollow) for e in a.matrices[0].legend.entries if e.colour}
    assert swatches == {
        ("00b050", "Preferred", None),
        ("ffc000", "Eligible", None),
        ("ff0000", "Limited Eligibility", True),  # the ring
        ("ff0000", "Ineligible", False),  # the dot
    }


def test_every_page_is_read_and_every_row_is_a_named_class_with_its_segment_and_code(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    assert len(a.matrices) == 25 and not [m.page for m in a.matrices if m.is_quarantined]
    rows = [r for m in a.matrices for r in m.rows]
    assert len(rows) == 845
    assert not [r.label for r in rows if not r.label or r.label[0].isdigit()]
    assert all(r.section and r.code.startswith("SIC Code ") and not r.detail for r in rows)
    assert {m.caption for m in a.matrices} == {"Small Business Appetite Guide"}


def test_the_cells_compared_by_eye(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    for (pg, r), (label, segment, sic, marks) in BY_EYE.items():
        m, ss = next((m, ss) for m, ss in a.statements if m.page == pg)
        row = m.rows[r]
        assert (row.label, row.section, row.code) == (label, segment, f"SIC Code {sic}")
        got = {s.col: SHORT[s.meaning] for s in ss if s.row == r}
        assert "".join(got[c] for c in range(12)) == marks, (pg, label)


def test_every_red_mark_is_a_dot_and_no_cell_is_limited(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    meanings = Counter(s.meaning for _, ss in a.statements for s in ss)
    assert meanings == {"Preferred": 6269, "Ineligible": 3008, "Eligible": 863}


def test_two_codes_in_brackets_and_a_name_on_two_lines_are_read_whole(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    rows = {r.label: r for m in a.matrices if m.page == 2 for r in m.rows}
    assert rows["HVAC Contractors - Multiple"].code == "SIC Code (5075; 1711)"
    assert "Carpentry Contractors - Door, Window, or Garage Door Installation - Wood" in rows


def test_the_row_text_says_segment_class_and_code_and_the_identity_is_the_class(guide) -> None:  # type: ignore[no-untyped-def]
    d, a = guide
    rows = [
        c
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]
    first = next(
        c for c in rows if c.stable_path.endswith("key:advanced-manufacturing-aeronautical-parts")
    )
    assert first.text.startswith(
        "Small Business Appetite Guide - Advanced Tech Manufacturing - Advanced Manufacturing - "
        "Aeronautical Parts - SIC Code 3721 - Chubb BOP: Ineligible."
    )
    assert not any(c.stable_path.rsplit(":", 1)[1].isdigit() for c in rows)
