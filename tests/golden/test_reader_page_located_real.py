"""Page-text verification with locality on a REAL grid (ADR 0055, P4b B5), with the reader's REAL
recorded reply (tests/fixtures/reader_replies). No model is called. Skipped if the sample is absent
(ops/fetch_samples.py); pinned by tests/golden/samples.json.

The pattern path used to quarantine the QBE consumer-goods grid behind a placeholder chunk, so its
classes verified only on the page text (page_located). With the pattern path gone (ADR 0056) the grid's
words are prose chunks, and the same classes verify on a chunk's own text.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from core.chunking.chunk import ChunkConfig, boilerplate, chunk_document
from core.chunking.pipeline import read_pdf
from core.enrichment.read_document import ReadConfig, derive, load_pair
from core.enrichment.reader_ingest import section_chunks
from core.enrichment.sections_rows import Context
from core.models.context import GLOBAL, CallScope
from tests.conftest import build_settings

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
QBE = "qbe-consumer-goods-appetite-grid.pdf"
REPLY = "qbe-consumer-goods-appetite-grid.json"
SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
NO_LEGEND = {"reading": {"legend": []}, "failure": None, "prompt_version": "none"}


def _setup() -> tuple[Any, Any, list[Any], ReadConfig, list[str]]:
    path = HERE.parent / "fixtures" / "samples" / QBE
    if not path.exists():
        pytest.skip(f"{QBE} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    manifest = json.loads((HERE / "samples.json").read_text())
    assert hashlib.sha256(data).hexdigest() == manifest[QBE]["sha256"], "a new edition"
    reply = json.loads((HERE.parent / "fixtures" / "reader_replies" / REPLY).read_text())
    half = reply["pages"]["1"]["sections"]
    labels = [c["label"] for s in half["reading"]["sections"] for c in s["classes"]]
    doc = read_pdf(data)
    chunks = chunk_document(doc, ChunkConfig("carrier_published"), boilerplate(doc))
    pairs = {1: load_pair({"sections": half, "legend": NO_LEGEND})}
    settings = build_settings()
    cfg = ReadConfig(SCOPE, "alias-test", Context(()), row_tol=settings.status_row_tol_points,
                     sections_version=half["prompt_version"], wrap=settings.label_wrap)  # fmt: skip
    return doc, pairs, chunks, cfg, labels


def test_qbe_consumer_goods_classes_verify_on_the_pages_own_chunks() -> None:
    """Measured 2026-12-13 with the pattern chunker: the grid's words were on no chunk, so 24 of 24
    classes verified only through the quarantined placeholder (page_located). Measured 2026-12-17 with
    prose-only chunking (ADR 0056): no placeholder; the grid's words are prose, and the same 24 classes,
    rows, conditions and section chunk come out, each class verified on a chunk's own text."""
    doc, pairs, chunks, cfg, labels = _setup()
    assert len(labels) == 24
    assert not any(c.is_quarantined for c in chunks if c.page_start == 1)
    read = derive(doc, pairs, chunks, cfg)
    verified = {label for _, d in read.rows for label, _ in d.classes}
    assert set(labels) <= verified and read.counts.get("unverified_class", 0) == 0
    assert sum(len(d.rows) for _, d in read.rows) == 24
    built = section_chunks(doc, pairs, chunks, cfg)
    printed = {line for sec, _ in built for line in sec.text.splitlines()}
    assert set(labels) <= printed
