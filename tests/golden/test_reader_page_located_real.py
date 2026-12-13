"""Page-text verification with locality on a REAL grid (ADR 0055, P4b B5), with the reader's REAL
recorded reply (tests/fixtures/reader_replies). No model is called. Skipped if the sample is absent
(ops/fetch_samples.py); pinned by tests/golden/samples.json.

The pattern path quarantines the QBE consumer-goods grid: its chunk text is a placeholder, so no class
label is in any chunk. Before B5 the reader verified none of them; with a quarantined chunk on the
page, each class that grid.place_labels places verifies on the page text, marked page_located.
"""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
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
    doc, a = read_pdf(data)
    chunks = chunk_document(doc, a, ChunkConfig("carrier_published"), boilerplate(doc))
    pairs = {1: load_pair({"sections": half, "legend": NO_LEGEND})}
    settings = build_settings()
    cfg = ReadConfig(SCOPE, "alias-test", Context(None, ()), row_tol=settings.status_row_tol_points,
                     sections_version=half["prompt_version"], wrap=settings.label_wrap)  # fmt: skip
    return doc, pairs, chunks, cfg, labels


def test_qbe_consumer_goods_classes_verify_on_the_page_only_with_the_quarantined_chunk() -> None:
    """Measured 2026-12-13: page 1 holds two chunks, the quarantined grid placeholder and one prose
    chunk. Without page verification (no quarantined chunk) 0 of 24 classes verify; with it 24 of 24,
    every one placed once, and the page's section chunk prints all 24 labels."""
    doc, pairs, chunks, cfg, labels = _setup()
    assert len(labels) == 24
    assert [c.is_quarantined for c in chunks if c.page_start == 1].count(True) == 1
    before = [replace(c, is_quarantined=False) for c in chunks]
    old = derive(doc, pairs, before, cfg)
    assert old.counts["classes_verified_on_page"] == 0
    assert old.counts["unverified_class"] == 24
    assert section_chunks(doc, pairs, before, cfg) == []
    new = derive(doc, pairs, chunks, cfg)
    assert new.counts["classes_verified_on_page"] == 24
    assert new.counts["unverified_class"] == 0
    built = section_chunks(doc, pairs, chunks, cfg)
    printed = {line for sec, _ in built for line in sec.text.splitlines()}
    assert set(labels) <= printed
