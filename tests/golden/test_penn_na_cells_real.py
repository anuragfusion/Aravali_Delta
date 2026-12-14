"""A1 (owner ruling 2026-12-14, ADR 0055 addendum) on a REAL grid: Penn National's appetite guide, page 31.
Its cells print "NA" where a line is not offered, and its key prints "N/A: Not Available for line of
business indicated". No model is called. Skipped if the sample is absent (ops/fetch_samples.py);
pinned by tests/golden/samples.json.

The key wordings are a STAND-IN for a legend reply: the four wordings exactly as printed in the page's
key (the code finds each on the page). The class labels are the page's own, as printed. Nothing here
is a level: what a wording means is a person's confirmation (ADR 0050).
"""

import hashlib
import json
from pathlib import Path

import pytest

from core.chunking.page_key import document_keys
from core.chunking.parse import render_pages
from core.chunking.pipeline import read_pdf
from core.chunking.render import PageImage
from core.enrichment.grid_rows import CellConfig, read_cells
from tests.conftest import build_settings

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
PENN = "penn-national-appetite-guide.pdf"
PAGE = 31
NOT_AVAILABLE = "Not Available for line of business indicated"
KEY = [
    "Target classes with minimal or no underwriting referral needed",
    "Additional underwriting information required to determine eligibility",
    "Not a desirable class",
    NOT_AVAILABLE,
]  # as printed in the page's key
CLASSES = [
    "Kennel - Breeding, Boarding or Sales",
    "Labor Union Offices",
    "Lamp Shade Mfg.",
    "Lamps or Lanterns Mfg. - Electric",
    "Lamps or Lanterns Mfg. - Other than Electric",
    "Land - Occupied by Persons Other than the Insured for Business Purposes (Lessor's Risk Only)",
    "Landscape Gardening - No Tree Service or Removal or Excavation (5) - Office and/or Shop",
    "Laundries and Dry Cleaners - Self-service",
    "Laundries and Dry Cleaning Plants",
    "Laundry Rental Service",
    "Laundry/Dry Clean Store: Use Petrol Solve & Having < 3 pick-up station",
    "Laundry/Dry Clean Store: Use Synth Solve & Having < 3 pick-up station",
    "Laundry/Dry Cleaning or Dyeing Receiving Stations",
    "Lawn Care Services",
    "Lawn Sprinkler Installation - Office and/or Shop",
    "Lawyers - Condominium - Office - Lessor's Risk Only",
    "Lawyers - Office",
]  # fmt: skip  every class on page 31, as printed (a row's band is read between its neighbours)
PRINTED_NA = {  # the BOP cells that print "NA" on page 31, by eye on the rendered page
    "Kennel - Breeding, Boarding or Sales", "Labor Union Offices", "Lamp Shade Mfg.",
    "Lamps or Lanterns Mfg. - Electric", "Lamps or Lanterns Mfg. - Other than Electric",
    "Land - Occupied by Persons Other than the Insured for Business Purposes (Lessor's Risk Only)",
    "Laundries and Dry Cleaning Plants", "Laundry Rental Service", "Lawn Care Services",
}  # fmt: skip


def _cells(wordings: list[str]) -> dict[tuple[str, str | None], tuple[str | None, str]]:
    path = HERE.parent / "fixtures" / "samples" / PENN
    if not path.exists():
        pytest.skip(f"{PENN} absent: run ops/fetch_samples.py")
    data = path.read_bytes()
    pinned = json.loads((HERE / "samples.json").read_text())[PENN]["sha256"]
    assert hashlib.sha256(data).hexdigest() == pinned
    s = build_settings()
    doc, _ = read_pdf(data)
    page = next(p for p in doc.pages if p.number == PAGE)
    image = PageImage.from_png(render_pages(data, [PAGE], dpi=s.reader_dpi)[PAGE], page.width)
    keys = document_keys([(page, image)], wordings)
    cfg = CellConfig(s.swatch_ink_band, s.swatch_ink_near_edge, s.label_wrap)
    return {
        (c.label, c.header): (c.wording, c.reason)
        for c in read_cells(page, image, CLASSES, keys, cfg)
    }


def test_penn_na_cells_take_the_not_available_wording_the_key_prints() -> None:
    got = _cells(KEY)
    na = {(label, head) for (label, head), (wording, _) in got.items() if wording == NOT_AVAILABLE}
    assert na == {(label, "BOP") for label in PRINTED_NA}


def test_penn_every_other_cell_reads_as_it_did_without_the_abbreviation_key() -> None:
    before, after = _cells(KEY[:3]), _cells(KEY)
    changed = {k for k in after if after[k] != before.get(k)}
    assert changed == {(label, "BOP") for label in PRINTED_NA}
    assert all(
        before.get(k, (None, "empty"))[0] is None for k in changed
    )  # they were no row before
