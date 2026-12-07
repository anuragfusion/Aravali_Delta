"""Chubb's two label columns, Segment and Business Type, read from the real guides (ADR 0036)."""

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.pipeline import read_pdf
from tests.golden.test_real_guides import CHUBB, sample

pytestmark = pytest.mark.golden
CHUBB_2026 = "chubb-access-small-business-appetite-guide-2026.pdf"


def page_two(name: str):  # type: ignore[no-untyped-def]
    d, a = read_pdf(sample(name))
    return d, a, next(m for m in a.matrices if m.page == 2)


def test_every_row_of_the_2026_guide_page_two_has_a_segment() -> None:
    _, _, m = page_two(CHUBB_2026)
    assert len(m.rows) == 33 and all(r.section for r in m.rows)
    assert len({r.section for r in m.rows}) == 12
    assert m.rows[0].section == "Clubs/ Associations"  # a name on two lines, in order


def test_oil_and_gas_and_mining_are_no_longer_a_bare_qualifier() -> None:
    # the page: Segment "Oil and Gas" | Business Type "except Pipeline Operations" (page 2, rows 31-33)
    _, a, m = page_two(CHUBB_2026)
    assert [m.rows[i].section for i in (30, 31, 32)] == ["Oil and Gas", "Mining", "Public Sector"]
    labels = {s.row_label for mm, ss in a.statements for s in ss if mm.page == 2}
    assert {
        "Oil and Gas except Pipeline Operations",
        "Mining except Coal & Gold Dredging",
    } <= labels
    assert not {"except Pipeline Operations", "except Coal & Gold Dredging"} & labels
    assert "Conservations/Preserves" in labels  # an ordinary label keeps its own name


def test_the_row_chunk_text_names_the_segment_so_a_lexical_search_finds_it() -> None:
    d, a, _ = page_two(CHUBB_2026)
    rows = [
        c for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row" and "Pipeline Operations" in c.text
    ]  # fmt: skip
    assert len(rows) == 1 and "Oil and Gas" in rows[0].text
    assert rows[0].stable_path.endswith("key:except-pipeline-operations")  # identity unchanged


def test_the_2024_guide_also_gets_its_segments() -> None:
    _, _, m = page_two(CHUBB)
    assert len(m.rows) == 33 and all(r.section for r in m.rows)
