"""page_keys on a REAL appetite grid (ADR 0055, P4b B1): the key the page prints, measured, and nothing
refused. Skipped if the sample is absent (ops/fetch_samples.py); pinned by tests/golden/samples.json.

The QBE consumer-goods grid prints one key line: three drawn circles of ONE colour, full, half and
empty, each followed by its wording. Only rendered ink tells them apart.
"""

import hashlib
import json
from pathlib import Path

import pytest

from core.chunking.page_key import page_keys
from core.chunking.parse import parse_pdf, render_pages
from core.chunking.render import PageImage
from tests.conftest import build_settings

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
QBE = "qbe-consumer-goods-appetite-grid.pdf"
PRINTED_KEY = ["Strong Appetite", "Judicious Appetite", "Restricted Appetite"]  # as printed, page 1


def test_qbe_consumer_goods_key_is_found_whole_and_nothing_refused() -> None:
    path = HERE.parent / "fixtures" / "samples" / QBE
    if not path.exists():
        pytest.skip(f"{QBE} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    manifest = json.loads((HERE / "samples.json").read_text())
    assert hashlib.sha256(data).hexdigest() == manifest[QBE]["sha256"], "a new edition"
    page = parse_pdf(data).pages[0]
    png = render_pages(data, [1], dpi=build_settings().reader_dpi)[1]
    got = page_keys(page, PageImage.from_png(png, page.width), PRINTED_KEY)
    assert got.refused == {}
    assert [k.wording for k in got.keys] == PRINTED_KEY
    assert {k.how for k in got.keys} == {"swatch"}
    assert len({k.sig for k in got.keys}) == 3
    assert len({k.sig.colour for k in got.keys}) == 1  # one colour: ink is the only difference
    inks = [k.sig.ink for k in got.keys]
    assert all(i is not None for i in inks)
    assert inks == sorted(inks, reverse=True)  # full, half, empty
