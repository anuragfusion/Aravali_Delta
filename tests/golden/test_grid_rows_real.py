"""grid_rows on a REAL appetite grid (ADR 0055, P4b B4): the QBE consumer-goods grid with the page
reader's recorded class labels (tests/fixtures/reader_replies). Skipped if the sample is absent
(ops/fetch_samples.py); pinned by tests/golden/samples.json.

The confirmations in the second test are TEST values made in the test (fictitious codes, and levels
given to the three printed wordings): they stand for a named human's confirmation and are NOT claims
about what the document means.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from core.chunking.parse import parse_pdf, render_pages
from core.chunking.render import PageImage
from core.enrichment.confirmed_levels import level_table
from core.enrichment.grid_rows import (
    CellConfig,
    CellMeaning,
    GridContext,
    read_cells,
    rows_from_cells,
)
from core.models.legend import StoredLegendEntry
from tests.conftest import build_settings

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
QBE = "qbe-consumer-goods-appetite-grid.pdf"
REPLY = "qbe-consumer-goods-appetite-grid.json"
PRINTED_KEY = ["Strong Appetite", "Judicious Appetite", "Restricted Appetite"]  # as printed, page 1
HEADERS = ["Auto", "General Liability", "Property", "Umbrella", "Workers' Comp"]  # as printed


def _cells() -> tuple[CellMeaning, ...]:
    path = HERE.parent / "fixtures" / "samples" / QBE
    if not path.exists():
        pytest.skip(f"{QBE} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    manifest = json.loads((HERE / "samples.json").read_text())
    assert hashlib.sha256(data).hexdigest() == manifest[QBE]["sha256"], "a new edition"
    reply = json.loads((HERE.parent / "fixtures" / "reader_replies" / REPLY).read_text())
    sections = reply["pages"]["1"]["sections"]["reading"]["sections"]
    labels = [c["label"] for s in sections for c in s["classes"]]
    s = build_settings()
    page = parse_pdf(data).pages[0]
    img = PageImage.from_png(render_pages(data, [1], dpi=s.reader_dpi)[1], page.width)
    cfg = CellConfig(s.swatch_ink_band, s.swatch_ink_near_edge, s.label_wrap)
    return read_cells(page, img, labels, PRINTED_KEY, cfg)


def test_qbe_consumer_goods_with_no_confirmation_writes_nothing() -> None:
    """Measured 2026-12-13: 120 cells, each with a wording; no code confirmed, so 0 rows and 120
    counted rows_no_code; the five printed headers are queued as lob candidates."""
    got = rows_from_cells(_cells(), {}, {}, 1, GridContext({}, "r-test"))
    assert got.counts["cells"] == got.counts["cells_with_wording"] == 120
    assert (got.counts["rows_written"], got.counts["rows_no_code"]) == (0, 120)
    assert got.counts["near_miss"] == 0
    assert [c.wording for c in got.lobs] == HEADERS


def test_qbe_consumer_goods_with_test_confirmations_writes_120_cell_rows() -> None:
    now = datetime(2026, 12, 13, tzinfo=UTC)
    test_levels = ["target", "acceptable", "restricted"]  # TEST values, not the document's meaning
    entries = [
        StoredLegendEntry(
            UUID(int=i + 1), UUID(int=99), 1, "legend", None, False, w, w, lvl, "anurag", now
        )  # fmt: skip
        for i, (w, lvl) in enumerate(zip(PRINTED_KEY, test_levels, strict=True))
    ]
    codes = {(1, h): (f"code-{i}",) for i, h in enumerate(HEADERS)}  # TEST codes, fictitious
    table = level_table(entries, build_settings().confirmed_level_confidence)
    got = rows_from_cells(_cells(), table, codes, 1, GridContext({}, "r-test"))
    assert got.counts["rows_written"] == 120 and got.counts["rows_no_code"] == 0
    assert {dict(r.reader)["level_source"] for r in got.rows} == {"cell"}
    assert {r.appetite for r in got.rows} <= set(test_levels)
    by_level = {lvl: sum(r.appetite == lvl for r in got.rows) for lvl in test_levels}
    # measured 2026-12-13: 74 / 31 / 15 (B2's 75 / 32 / 16 also counted the three key swatches)
    assert by_level == {"target": 74, "acceptable": 31, "restricted": 15}
