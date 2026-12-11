"""The reading report's pure parts: names, totals, one document's report and its summary line.
In-memory chunks with neutral text; nothing is read from a database or a store."""

import json
from dataclasses import asdict
from uuid import uuid4

import pytest

from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.ingest import IncomingChunk, SourceRow
from core.models.tables import PageAccount
from ops.reading_report import Target, build_report, file_name, summary_row, totals, write

pytestmark = pytest.mark.unit


def doc(pages: int = 1, height: float = 9.0) -> ParsedDocument:
    words = (Word("alpha beta", BBox(50, 100, 110, 100 + height)),)
    return ParsedDocument(tuple(Page(i + 1, 600, 800, words, ()) for i in range(pages)), "t", "0")


def target() -> Target:
    source = SourceRow(uuid4(), "GLOBAL", "carrier_published", None, "active")
    return Target(
        "Carrier A", "https://example.test/guides/guide.pdf?v=2", source, uuid4(), "k", "US"
    )


def chunk(kind: str, text: str = "Alpha", quarantined: bool = False) -> IncomingChunk:
    return IncomingChunk(
        f"h-{kind}-{text}", "slot", "Heading > Text", "Heading", 0, text, 1, kind,
        "carrier_published", is_quarantined=quarantined, page_start=1,
        quarantine_reason="unreadable_table: no_legend" if quarantined else None,
    )  # fmt: skip


def account(page: int, unaccounted: int) -> PageAccount:
    return PageAccount(page, 10, 2, 0, 8 - unaccounted, 0, 0, unaccounted, ("Gamma",))


def test_the_file_name_is_the_last_path_segment_without_the_query() -> None:
    assert file_name("https://example.test/a/b/guide.pdf?v=2") == "guide.pdf"
    assert file_name("https://example.test/a/") == "a"


def test_totals_add_the_pages_and_give_the_unaccounted_share() -> None:
    t = totals([account(1, 1), account(2, 3)])
    assert t["words"] == 20 and t["unaccounted"] == 4 and t["unaccounted_share"] == 0.2
    assert totals([])["unaccounted_share"] == 0.0


def test_a_report_counts_kinds_lists_table_row_hashes_and_keeps_every_chunk() -> None:
    cs = [chunk("prose"), chunk("table_row", "Beta"), chunk("table_block", quarantined=True)]
    r = build_report(target(), doc(pages=2), cs, [account(1, 1)], None)
    assert r.file == "guide.pdf" and r.pages == 2 and r.title_scope is None
    assert r.chunks_by_kind == {"prose": 1, "table_block (quarantined)": 1, "table_row": 1}
    assert r.table_row_hashes == ["h-table_row-Beta"]
    assert [c["quarantined"] for c in r.chunks] == [None, None, "unreadable_table: no_legend"]


def test_a_summary_line_carries_the_totals(tmp_path) -> None:  # type: ignore[no-untyped-def]
    r = build_report(target(), doc(), [chunk("prose")], [account(1, 2)], None)
    row = summary_row(r)
    assert row["unaccounted"] == 2 and row["chunks"] == 1 and row["title_scope"] == ""
    assert row["body_height"] == 9 and row["tolerance_share"] == 0.33 and row["body_gap"] is None
    write(tmp_path, [r], [("https://example.test/x.pdf", "refused: no_chunks")])
    [one] = [p for p in tmp_path.glob("*.json") if p.name != "skipped.json"]
    assert json.loads(one.read_text())["totals"] == asdict(r)["totals"]
    assert (tmp_path / "summary.csv").read_text().splitlines()[0].startswith("carrier,file,pages")
    assert json.loads((tmp_path / "skipped.json").read_text())[0]["why"] == "refused: no_chunks"


def test_a_document_with_no_text_reports_no_body_and_no_share() -> None:
    empty = ParsedDocument((Page(1, 600, 800, (), ()),), "t", "0")
    row = summary_row(build_report(target(), empty, [], [], None))
    assert row["body_height"] is None and row["tolerance_share"] is None
