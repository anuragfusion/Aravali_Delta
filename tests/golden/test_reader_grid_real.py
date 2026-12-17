"""The grid step wired into the reader run (ADR 0055, P4b B6) on a REAL grid: the QBE consumer-goods
grid with the page reader's REAL recorded sections reply (tests/fixtures/reader_replies). No model is
called. Skipped if the sample is absent (ops/fetch_samples.py); pinned by tests/golden/samples.json.

The recorded fixture holds no legend half. The legend half below is a STAND-IN, not a recorded legend
reply: no legend reader was run on this document. It is the three key wordings exactly as printed on
page 1, each its own evidence (the code verifies both on the page), with no mark. A recorded legend
reply could differ (a missed or extra wording); this test does not show what the legend reader says. Codes and levels in the second test are TEST values made in the test
(fictitious codes; levels given to the printed wordings): they stand for a named human's confirmation
and are NOT claims about what the document means.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from core.chunking.chunk import ChunkConfig, boilerplate, chunk_document
from core.chunking.pipeline import read_pdf
from core.enrichment.confirmed_levels import level_table
from core.enrichment.grid_rows import CellConfig
from core.enrichment.read_document import ReadConfig
from core.enrichment.reader_ingest import ReaderGiven, ReaderResult, llm_read_silent, renderer
from core.enrichment.sections_rows import Context
from core.models.context import GLOBAL, CallScope
from core.models.legend import StoredLegendEntry
from tests.conftest import build_settings

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
QBE = "qbe-consumer-goods-appetite-grid.pdf"
REPLY = "qbe-consumer-goods-appetite-grid.json"
SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
PRINTED_KEY = ["Strong Appetite", "Judicious Appetite", "Restricted Appetite"]  # as printed, page 1
HEADERS = ["Auto", "General Liability", "Property", "Umbrella", "Workers' Comp"]  # as printed
JOINED = (
    "Auto General Liability Property Umbrella Workers' Comp"  # the reply's line for the section
)


class NoModel:
    async def llm_extract_page(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("a stored reply must never call the model")


class Counted:
    def __init__(self, inner: Any) -> None:
        self.inner, self.asked = inner, []  # type: ignore[var-annotated]

    async def __call__(self, pages: list[int]) -> Any:
        self.asked.append(pages)
        return await self.inner(pages)


async def _run(
    codes: Any = None, table: Any = None, key: list[str] = PRINTED_KEY
) -> tuple[ReaderResult, Counted]:
    path = HERE.parent / "fixtures" / "samples" / QBE
    if not path.exists():
        pytest.skip(f"{QBE} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    manifest = json.loads((HERE / "samples.json").read_text())
    assert hashlib.sha256(data).hexdigest() == manifest[QBE]["sha256"], "a new edition"
    reply = json.loads((HERE.parent / "fixtures" / "reader_replies" / REPLY).read_text())
    half = reply["pages"]["1"]["sections"]
    legend = {"reading": {"legend": [{"mark": None, "wording": w, "evidence": w}
                                     for w in key]},
              "failure": None, "prompt_version": "legend-v1"}  # fmt: skip
    doc = read_pdf(data)
    assert [p.number for p in doc.pages] == [1]
    chunks = chunk_document(doc, ChunkConfig("carrier_published"), boilerplate(doc))
    s = build_settings()
    cfg = ReadConfig(SCOPE, "alias-test", Context(()), table=table or {},
                     row_tol=s.status_row_tol_points, sections_version=half["prompt_version"],
                     wrap=s.label_wrap,
                     cells=CellConfig(s.swatch_ink_band, s.swatch_ink_near_edge, s.label_wrap))  # fmt: skip
    render = Counted(renderer(data, s))
    stored = {(1, "sections"): half, (1, "legend"): legend}
    out = await llm_read_silent(
        NoModel(), doc, chunks, cfg, ReaderGiven(stored, codes or {}, render)
    )  # type: ignore[arg-type]
    return out, render


async def test_qbe_grid_in_the_run_queues_the_headers_and_writes_nothing_unconfirmed() -> None:
    """Measured 2026-12-13: zero model calls, page 1 rendered for the grid; 24 classes verify on the
    page; 120 cells all hit a key wording, 0 unknown, 0 near misses; no code, so 0 rows and 120
    rows_no_code; the 24 section rows under the joined line are dropped and the joined line is not
    queued: the five printed headers are."""
    out, render = await _run()
    assert render.asked == [[1]] and out.new_halves == {}
    c = out.counts
    assert c is not None
    assert c.get("unverified_class", 0) == 0  # all 24 verify on the page's prose chunk (ADR 0056)
    assert (c["grid_cells"], c["grid_cell_hits"], c["grid_unknown"], c["grid_near_miss"]) == (
        120, 120, 0, 0,
    )  # fmt: skip
    assert (c["rows_written"], c["rows_no_code"], c["grid_rows_no_code"]) == (0, 120, 120)
    assert c["grid_section_rows_dropped"] == 24 and c["grid_section_line_ignored"] == 1
    assert c["grid_unknown_unmeasurable_mark"] == 0
    assert c["grid_unknown_key_looks_incomplete"] == 0  # B8: the full printed key does not flag
    assert c["grid_pages"] == 1  # B7: the one page, its key the document's
    assert not any(v for k, v in c.items() if k.startswith("grid_key_refused_"))
    lobs = [x.wording for x in out.legend if x.kind == "lob"]
    assert lobs == HEADERS and JOINED not in lobs
    assert all(sec.appetite == () for sec in out.sections)


async def test_qbe_grid_in_the_run_with_test_confirmations_writes_120_cell_rows() -> None:
    now = datetime(2026, 12, 13, tzinfo=UTC)
    test_levels = ["target", "acceptable", "restricted"]  # TEST values, not the document's meaning
    entries = [
        StoredLegendEntry(
            UUID(int=i + 1), UUID(int=99), 1, "legend", None, False, w, w, lvl, "anurag", now
        )  # fmt: skip
        for i, (w, lvl) in enumerate(zip(PRINTED_KEY, test_levels, strict=True))
    ]
    codes = {(1, h): (f"code-{i}",) for i, h in enumerate(HEADERS)}  # TEST codes, fictitious
    codes[(1, JOINED)] = ("code-joined",)  # a code for the joined line must give no grid row
    table = level_table(entries, build_settings().confirmed_level_confidence)
    out, _ = await _run(codes, table)
    rows = [r for sec in out.sections for r in sec.appetite]
    assert len(rows) == 120 and out.counts is not None and out.counts["rows_written"] == 120
    assert {r.lob_code for r in rows} == {f"code-{i}" for i in range(5)}
    assert {dict(r.reader)["level_source"] for r in rows} == {"cell"}
    assert {dict(r.reader)["lob_text"] for r in rows} == set(HEADERS)
    by_level = {lvl: sum(r.appetite == lvl for r in rows) for lvl in test_levels}
    assert by_level == {"target": 74, "acceptable": 31, "restricted": 15}  # as B4 measured


@pytest.mark.parametrize("missed", PRINTED_KEY)
async def test_qbe_grid_a_legend_missing_one_wording_flags_and_no_cell_gets_a_wording(
    missed: str,
) -> None:
    """ADR 0055 B8 on the real grid: the stand-in legend with one printed wording left out (as a
    legend reader that missed it would give). The missed wording's swatch stands beside its printed
    label in the key row, so the drawn key looks incomplete: no cell is named (a cell of the missed
    wording could otherwise match a same-colour neighbour within the ink band), all 120 unknown."""
    out, _ = await _run(key=[w for w in PRINTED_KEY if w != missed])
    c = out.counts
    assert c is not None
    assert (c["grid_cells"], c["grid_cell_hits"], c["grid_unknown"]) == (120, 0, 120)
    assert c["grid_unknown_key_looks_incomplete"] > 0
    assert all(sec.appetite == () for sec in out.sections)
