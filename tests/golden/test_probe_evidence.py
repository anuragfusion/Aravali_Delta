"""The evidence behind each drafted probe question (tests/probe/dev_questions.md) must exist in the
chunks of the real guide it comes from. A question whose evidence was dropped in parsing can never
be answered by any retrieval, so a recall number measured without this would partly measure parsing.

The needles are the exact words of the guide, checked by eye on the rendered pages (2026-12-03)."""

import hashlib
import json
from pathlib import Path

import pytest

from core.chunking.chunk import ChunkConfig, boilerplate, chunk_document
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
# (question, guide, text that must appear in ONE chunk). Table-cell evidence (Q1-11, Q13: "class - line:
# level") was the pattern path's row text; the reader reads tables now, and those needles retired with it
# (ADR 0056, retired tests).
GAP_14 = pytest.mark.xfail(
    strict=True,
    reason="ADR 0056: the footnote shares lines with a table column, so prose interleaves a class name "
    "into it; the pattern path split that column off. Known gap, not a pass",
)
EVIDENCE = [
    (11, "travelers", "Monoline GL coverage via TravelersExpress"),
    (12, "amtrust", "Subject to state construction defect guidelines"),
    pytest.param(
        14,
        "amtrust",
        "BOP not available in: AK, CA, FL, HI, MA, MD, NJ, NY, NC, PA, RI, TX, WA",
        marks=GAP_14,
    ),  # fmt: skip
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


@pytest.fixture(scope="module")
def chunks() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for key, name in GUIDES.items():
        path = SAMPLES / name
        if not path.exists():
            pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == MANIFEST[name]["sha256"]
        doc = read_pdf(data)
        out[key] = [
            (c.chunk_kind, c.text)
            for c in chunk_document(doc, ChunkConfig("carrier_published"), boilerplate(doc))
        ]
    return out


@pytest.mark.parametrize(("question", "guide", "needle"), EVIDENCE, ids=lambda v: str(v)[:40])
def test_the_evidence_for_each_question_is_in_a_chunk(
    chunks: dict[str, list[tuple[str, str]]], question: int, guide: str, needle: str
) -> None:
    held = [text for _, text in chunks[guide] if needle.lower() in text.lower()]
    assert held, f"Q{question}: {needle!r} is in no chunk of {guide}"


@pytest.mark.parametrize("guide", ["amtrust", "chubb"])
def test_the_panel_text_is_still_kept_as_prose(
    chunks: dict[str, list[tuple[str, str]]], guide: str
) -> None:
    prose = [t for kind, t in chunks[guide] if kind == "prose"]
    assert any(
        KEPT[guide] in t for t in prose
    )  # the panel's headline is the chunk's heading, its bullets the text
