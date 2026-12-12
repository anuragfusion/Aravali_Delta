"""Appetite rows from the five real general guides (ADR 0027). The PDFs are fetched by
ops/fetch_samples.py; the committed summary is the regression artifact (GOLDEN_UPDATE=1 rewrites it).

The probe questions' cells (tests/probe/dev_questions.md) are asserted by name, so a mapping change
that would flip a documented answer fails here with the question number in the message."""

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.pipeline import read_pdf
from core.enrichment.appetite_rows import attach_appetite
from core.models.appetite import AppetiteDraft

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
SAMPLES = HERE.parent / "fixtures" / "samples"
MANIFEST = json.loads((HERE / "samples.json").read_text())
GUIDES = {
    "AmTrust": "amtrust-small-business-appetite-guide-mkt6404.pdf",
    "biBERK": "biberk-appetite-guide-commercial-lines-2021.pdf",
    "Chubb": "chubb-small-business-appetite-guide-2024.pdf",
    "CNA": "cna-small-business-2026-appetite-guide.pdf",
    "Travelers": "travelers-select-accounts-appetite-guide.pdf",
}
_cache: dict[str, tuple[list[AppetiteDraft], tuple[str, ...]]] = {}


def rows(carrier: str) -> list[AppetiteDraft]:
    if carrier not in _cache:
        path = SAMPLES / GUIDES[carrier]
        if not path.exists():
            pytest.skip(f"{GUIDES[carrier]} not fetched: run `uv run python -m ops.fetch_samples`")
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == MANIFEST[GUIDES[carrier]]["sha256"]
        doc, a = read_pdf(data)
        chunks = chunk_document(doc, a, ChunkConfig("carrier_published"), boilerplate(doc))
        chunks, skipped = attach_appetite(chunks, carrier)
        _cache[carrier] = ([d for c in chunks for d in c.appetite], skipped)
    return _cache[carrier][0]


def one(carrier: str, row: str, lob: str) -> AppetiteDraft:
    hits = [d for d in rows(carrier) if d.class_label.startswith(row) and d.lob_code == lob]
    assert len(hits) == 1, f"{carrier} {row} {lob}: {len(hits)} rows"
    return hits[0]


def test_the_summary_of_every_guide_is_the_one_approved() -> None:
    got = {
        c: {
            "rows": len(rows(c)),
            "skipped": list(_cache[c][1]),
            "by_lob_and_level": dict(
                sorted(Counter(f"{d.lob_code}:{d.appetite}" for d in rows(c)).items())
            ),
        }
        for c in GUIDES
    }
    path = HERE / "expected" / "appetite_rows.json"
    if os.environ.get("GOLDEN_UPDATE") or not path.exists():
        path.write_text(json.dumps(got, indent=1) + "\n")
    assert json.loads(path.read_text()) == got, "the rows changed. Review the diff and commit it."


@pytest.mark.parametrize("carrier", list(GUIDES))
def test_no_cell_is_lost_no_word_is_unmapped_and_every_row_has_its_evidence(carrier: str) -> None:
    r = rows(carrier)
    assert r and _cache[carrier][1] == ()  # nothing skipped: every column names a known line
    assert all(d.evidence and d.page >= 1 and d.raw_label and d.class_label for d in r)
    assert all(0 < d.confidence <= 1 for d in r)


# (question number in tests/probe/dev_questions.md, carrier, row, line, expected level, carrier's word)
PROBE = [
    (1, "AmTrust", "Lawyers Office", "BOP", "target", "Preferred"),
    (2, "AmTrust", "Lawyers Office", "EPLI", "declined", "Ineligible or Not Available at this time"),
    (3, "AmTrust", "Real Estate Agents", "AUTO", "declined", "Ineligible or Not Available at this time"),
    (4, "CNA", "Painting - interior", "AUTO", "restricted", "Selectively or not written"),
    (5, "CNA", "Concrete construction", "WC", "restricted", "Potential P&C program capability - subject to underwriting criteria"),
    (6, "Chubb", "Pharmacies", "EPLI", "restricted", "Limited or No App"),
    (7, "Chubb", "Cell Phone Stores", "BOP", "restricted", "Limited or No App"),
    (7, "Chubb", "Cell Phone Stores", "GL", "restricted", "Limited or No App"),
    (8, "biBERK", "Child Daycare", "GL", "declined", "No"),
    (9, "Travelers", "Roofers", "BOP", "declined", "IT'S NOT YOU; IT'S US"),
    (9, "Travelers", "Roofers", "PKG", "declined", "IT'S NOT YOU; IT'S US"),
    (10, "Chubb", "Website Design", "EO", "target", "Strong Appetite"),
    (13, "CNA", "Flooring installation", "WC", "unknown", "Both marks are shown"),
]  # fmt: skip


@pytest.mark.parametrize("case", PROBE)
def test_the_cells_behind_the_probe_questions_map_as_decided(
    case: tuple[int, str, str, str, str, str],
) -> None:
    q, carrier, row, lob, level, word = case
    d = one(carrier, row, lob)
    assert d.appetite == level and d.raw_label.startswith(word), f"probe question {q}"


def test_a_chubb_class_without_the_plus_has_no_eo_row() -> None:
    """Absence of a "+" is not a decline: the row simply does not exist (ADR 0027)."""
    assert not [d for d in rows("Chubb") if d.class_label.startswith("Hair") and d.lob_code == "EO"]


def test_a_starred_row_keeps_its_footnote_and_its_level() -> None:
    d = one("AmTrust", "Engineers or Architects", "BOP")
    assert d.class_label == "Engineers or Architects" and d.appetite == "target"
    assert d.footnote and "construction defect" in d.footnote and d.confidence < 0.9


def test_an_other_companys_paper_is_never_read_as_the_carriers_appetite() -> None:
    swatch = [d for d in rows("Travelers") if "Northfield" in d.raw_label]
    assert swatch and all(d.appetite == "unknown" for d in swatch)


def test_a_travelers_row_note_is_a_condition_on_every_line_of_its_row() -> None:
    """ADR 0046 addendum 2026-12-12: the row's own note reaches the verdict's conditions."""
    got = [d for d in rows("Travelers") if d.class_label.startswith("Beauty Salons, Hairstylists")]
    assert got and all(
        d.row_note and d.row_note.text == "Permanent makeup/tattoos are not eligible." for d in got
    )


def test_a_biberk_row_note_naming_wc_is_a_condition_on_the_wc_row_only() -> None:
    note = "WC not eligible: FL, IL, ME, NH, NV, VA"
    junk = "Junk Removal (Non-Construction)"
    assert (wc := one("biBERK", junk, "WC").row_note) and wc.text == note
    assert one("biBERK", junk, "GL").row_note is None
    assert one("biBERK", junk, "BOP").row_note is None
