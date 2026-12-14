"""AmTrust's headed Segment column, read from the real BOP guide (ADR 0059).

The page: a "Segment" header cell left of "AmTrust Class Type"; each segment name printed once, at the top
of its group, not bold in the parse, no rules in the column; most pages hold a single segment. Compared by
eye with the rendered pages 1 and 2 on 2026-12-14: page 1 is all "Auto Service Repair", page 2 all
"Contractors".
"""

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.pipeline import read_pdf
from tests.golden.test_real_guides import sample

pytestmark = pytest.mark.golden
BOP = "amtrust-bop-appetite-guide-mkt6424.pdf"


def read():  # type: ignore[no-untyped-def]
    return read_pdf(sample(BOP))


def test_page_one_is_auto_service_repair_on_every_row() -> None:
    _, a = read()
    m = next(m for m in a.matrices if m.page == 1)
    assert len(m.rows) == 8
    assert {r.section for r in m.rows} == {"Auto Service Repair"}


def test_page_two_is_contractors_on_every_row() -> None:
    _, a = read()
    m = next(m for m in a.matrices if m.page == 2)
    assert len(m.rows) == 17
    assert {r.section for r in m.rows} == {"Contractors"}


def test_every_row_of_the_guide_has_a_segment() -> None:
    _, a = read()
    rows = [r for m in a.matrices for r in m.rows]
    assert rows and all(r.section for r in rows), [
        (m.page, r.label) for m in a.matrices for r in m.rows if not r.section
    ]


def test_the_class_name_is_unchanged_and_the_row_text_names_the_segment() -> None:
    d, a = read()
    labels = {s.row_label for m, ss in a.statements for s in ss if m.page == 1}
    # ADR 0036 option B: the class name keeps its own words
    assert {"Repair Shop - Minor", "Repair Shop - Major", "Auto Body Shop"} <= labels
    rows = [
        c
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]
    minor = next(c for c in rows if c.stable_path.endswith("key:repair-shop-minor"))
    assert "Auto Service Repair - Repair Shop - Minor" in minor.text
    assert "Auto Service Repair" not in minor.stable_path + minor.slot_key  # identity unchanged
