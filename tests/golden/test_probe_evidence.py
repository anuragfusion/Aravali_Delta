"""The evidence behind each drafted probe question (tests/probe/dev_questions.md) must exist in the
chunks of the real guide it comes from. A question whose evidence was dropped in parsing can never
be answered by any retrieval, so a recall number measured without this would partly measure parsing.

The needles are the exact words of the guide, checked by eye on the rendered pages (2026-12-03)."""

import hashlib
import json
from pathlib import Path

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.pipeline import read_pdf

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
SAMPLES = HERE.parent / "fixtures" / "samples"
MANIFEST = json.loads((HERE / "samples.json").read_text())
GUIDES = {
    "amtrust": "amtrust-small-business-appetite-guide-mkt6404.pdf",
    "biberk": "biberk-appetite-guide-commercial-lines-2021.pdf",
    "chubb": "chubb-small-business-appetite-guide-2024.pdf",
    "cna": "cna-small-business-2026-appetite-guide.pdf",
    "travelers": "travelers-select-accounts-appetite-guide.pdf",
}
BOTH = "Both marks are shown: Potential P&C program capability - subject to underwriting criteria; Actively written - within appetite"

# (question, guide, text that must appear in ONE chunk)
EVIDENCE = [
    (1, "amtrust", "Lawyers Office - BOP: Preferred"),
    (2, "amtrust", "Lawyers Office - EPLI: Ineligible or Not Available at this time"),
    (3, "amtrust", "Real Estate Agents - Auto: Ineligible or Not Available at this time"),
    (
        4,
        "cna",
        "(exterior painting limited to three stories or less) - AUTO+: Selectively or not written",
    ),
    (5, "cna", "Concrete construction - WORKERS' COMP: Potential P&C program capability"),
    (6, "chubb", "Pharmacies - Employment Practices: Limited or No App"),
    (7, "chubb", "Cell Phone Stores - Chubb BOP & GL: Limited or No App"),
    (8, "biberk", "Child Daycare - General Liability: No"),
    (9, "travelers", "Roofers - BOP/ PKG*: IT'S NOT YOU; IT'S US"),
    (10, "chubb", 'Website Design - Cyber; E&O indicated with "+": Strong Appetite'),
    (11, "travelers", "Sign Painting and Lettering - BOP/ PKG*: JUST RIGHT"),
    (11, "travelers", "Monoline GL coverage via TravelersExpress"),
    (12, "amtrust", "Subject to state construction defect guidelines"),
    (13, "cna", f"Flooring installation - WORKERS' COMP: {BOTH}"),
    (14, "amtrust", "BOP not available in: AK, CA, FL, HI, MA, MD, NJ, NY, NC, PA, RI, TX, WA"),
    (
        15,
        "biberk",
        "BOP Available: AZ, CA, CO, CT, FL, GA, IA, IL, IN, KS, MA, MD, MI, MN, MO, MS, NC, NE, NH, NJ, NV, NY, OH, PA, SC, TN, TX, VA, WA",
    ),
    (16, "biberk", "WC available: AZ, ND, NV, OH, WA, WY only"),
    (18, "biberk", "WC not eligible: FL, IL, ME, NH, NV, VA"),
    (19, "chubb", "Appetite differs in CA, FL & NY - and may vary in other locations"),
    (20, "cna", "may not be available in all states"),
    (21, "amtrust", "This is a small sample of total classes"),
    (23, "travelers", "Permanent makeup/tattoos are not eligible"),
    (24, "travelers", "No use of marijuana, including edible forms"),
    (25, "chubb", "comprehensive listing of all NAICS codes"),
    (0, "biberk", "Edition: August 12, 2021"),  # the effective date of the whole guide
]
KEPT = {"amtrust": "Competitive rates, expanding offerings", "chubb": "Scalable coverages"}
PANEL = ["Enjoy the backing", "Powerful Digital Solutions", "resources of a leading small business"]


@pytest.fixture(scope="module")
def chunks() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for key, name in GUIDES.items():
        path = SAMPLES / name
        if not path.exists():
            pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == MANIFEST[name]["sha256"]
        doc, a = read_pdf(data)
        out[key] = [
            (c.chunk_kind, c.text)
            for c in chunk_document(doc, a, ChunkConfig("carrier_published"), boilerplate(doc))
        ]
    return out


@pytest.mark.parametrize(("question", "guide", "needle"), EVIDENCE, ids=lambda v: str(v)[:40])
def test_the_evidence_for_each_question_is_in_a_chunk(
    chunks: dict[str, list[tuple[str, str]]], question: int, guide: str, needle: str
) -> None:
    held = [text for _, text in chunks[guide] if needle.lower() in text.lower()]
    assert held, f"Q{question}: {needle!r} is in no chunk of {guide}"


@pytest.mark.parametrize("guide", ["amtrust", "chubb"])
def test_a_marketing_side_panel_is_never_a_row_note(
    chunks: dict[str, list[tuple[str, str]]], guide: str
) -> None:
    rows = [t for kind, t in chunks[guide] if kind == "table_row"]
    assert rows and not [t for t in rows if any(p in t for p in PANEL) or "Row note:" in t]


@pytest.mark.parametrize("guide", ["amtrust", "chubb"])
def test_the_panel_text_is_still_kept_as_prose(
    chunks: dict[str, list[tuple[str, str]]], guide: str
) -> None:
    prose = [t for kind, t in chunks[guide] if kind == "prose"]
    assert any(
        KEPT[guide] in t for t in prose
    )  # the panel's headline is the chunk's heading, its bullets the text


def test_real_row_notes_are_still_attached_where_the_rules_run_through_them(
    chunks: dict[str, list[tuple[str, str]]],
) -> None:
    roofing = [t for k, t in chunks["biberk"] if k == "table_row" and "Roofing - Roofing" in t]
    roofers = [t for k, t in chunks["travelers"] if k == "table_row" and "Roofers" in t]
    assert any("WC available: AZ, ND, NV, OH, WA, WY only" in t for t in roofing)
    assert any("Available through Northfield E&S" in t for t in roofers)


def test_cnas_other_cells_are_unchanged_and_the_flooring_row_has_all_four(
    chunks: dict[str, list[tuple[str, str]]],
) -> None:
    flooring = [t for k, t in chunks["cna"] if k == "table_row" and "Flooring installation" in t]
    assert flooring and all(
        c in flooring[0] for c in ("BOP:", "AUTO+:", "WORKERS' COMP:", "UMBRELLA:")
    )
