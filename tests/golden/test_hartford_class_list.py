"""The Hartford's 21 state guides as class lists (ADR 0041, owner ruling 2026-12-08).

Page 1: "We offer all the following lines for all business classes listed on the next page", over three
bold lines (BOP, Workers' Compensation, Business Auto). Page 2: "Offer our total account solution to all
of these business classes" over a list with no marks. So every listed class is `acceptable` (one list,
no gradation; the two column headers are marketing framing and mean the same) for each of the three
lines, carries the footer's "Certain coverages vary by state ..." as its condition, and nothing is ever
declined: absence says nothing. The committed list of classes per guide is the regression artifact
(GOLDEN_UPDATE=1 rewrites it); the TX duplicates are the carrier's own and are kept, not corrected.
Names set without space glyphs are read as words from glyph advances (ADR 0042).
"""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import Analysis, analyse, boilerplate
from core.chunking.pipeline import read_pdf
from core.enrichment.appetite_rows import attach_appetite
from core.enrichment.decline import can_express_decline, legend_entries
from core.models.appetite import AppetiteDraft
from core.models.tables import ClassList
from tests.golden.test_real_guides import check_golden, only

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
SAMPLES = HERE.parent / "fixtures" / "samples"
MANIFEST = json.loads((HERE / "samples.json").read_text())
ALL = sorted(k.split("/", 1)[1] for k in MANIFEST if k.startswith("hartford/state_"))
# Nevada's list is spaced so that a wrapped name and the next class sit the same distance apart: where a
# class ends cannot be read from the layout, so no list is read (a gap), never merged names.
UNSEGMENTABLE = "state_appetite_guide_nv.pdf"
GUIDES = [g for g in ALL if g != UNSEGMENTABLE]
CARRIER = "The Hartford"
LINES = ("Business Owner's Policy (BOP)", "Workers' Compensation", "Business Auto")
CONDITION = "Certain coverages vary by state and may not be available to all businesses"
TX = "state_appetite_guide_ar_la_ok_tx.pdf"
_cache: dict[str, tuple[Any, Analysis]] = {}


def read(name: str) -> tuple[Any, Analysis]:
    if name not in _cache:
        path = SAMPLES / "hartford" / name
        if not path.exists():
            pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == MANIFEST[f"hartford/{name}"]["sha256"]
        _cache[name] = read_pdf(data)
    return _cache[name]


def class_list(name: str) -> ClassList:
    cl = read(name)[1].class_list
    assert cl is not None, f"{name}: no class list read"
    return cl


def labels(name: str) -> list[str]:
    return [i.label for i in class_list(name).items]


def drafts(name: str, a: Analysis | None = None) -> tuple[list[AppetiteDraft], tuple[str, ...]]:
    doc, analysis = read(name)
    chunks = chunk_document(doc, a or analysis, ChunkConfig("carrier_published"), boilerplate(doc))
    chunks, skipped = attach_appetite(chunks, CARRIER)
    return [d for c in chunks for d in c.appetite], skipped


@pytest.mark.parametrize("name", GUIDES)
def test_every_guide_reads_its_classes_for_the_three_lines_on_page_one(name: str) -> None:
    cl = class_list(name)
    assert (cl.scope_page, cl.page, cl.lob_labels) == (1, 2, LINES)
    assert len(cl.items) >= 40, f"{name}: {len(cl.items)} classes"
    rows, skipped = drafts(name)
    assert {d.lob_code for d in rows} == {"BOP", "WC", "AUTO"} and skipped == ()


@pytest.mark.parametrize("name", GUIDES)
def test_a_class_list_never_produces_a_decline(name: str) -> None:
    assert {(d.appetite, d.confidence) for d in drafts(name)[0]} == {("acceptable", 0.9)}


@pytest.mark.parametrize("name", GUIDES)
def test_absence_from_a_class_list_produces_no_row(name: str) -> None:
    """Rows are exactly the listed classes times the three lines: nothing for a class not listed."""
    rows = drafts(name)[0]
    assert sorted(d.class_label for d in rows) == sorted(
        label for label in labels(name) for _ in LINES
    )


@pytest.mark.parametrize("name", GUIDES)
def test_the_state_footer_is_on_every_row_so_it_is_a_disclaimer_and_not_a_condition(
    name: str,
) -> None:
    """ADR 0046, owner ruling 2026-12-09: a note on every row of a document tells no row from another.
    The attach rate is 100% in each guide, so the footer is carried once, as a disclaimer."""
    rows = drafts(name)[0]
    assert {d.footnote for d in rows} == {None}
    assert {d.disclaimers for d in rows} == {(CONDITION,)}


@pytest.mark.parametrize("name", GUIDES)
def test_a_class_list_document_records_it_cannot_express_decline(name: str) -> None:
    """The behaviour is "no decline"; the field records why: there is no legend to decline with."""
    assert can_express_decline(legend_entries(read(name)[1].matrices, CARRIER)) is False


def test_wrapped_labels_are_one_item() -> None:
    got = set(labels(TX))
    wrapped = {
        "Cable/Home Theater Installation",
        "Medical Device Mfg & Distributors",
        "Oil Change & Lubrication Services",
        "Sound & Communication Equipment, Installation & Repair",
        "IT Staffing, including Temporary IT Staffing",
    }
    assert wrapped <= got and "Electricians" in got
    # an industry label, a column header or half of a wrapped name is never a class
    assert not got & {"Construction", "Industry", "Installation", "Distributors", "Services"}


def test_the_carriers_own_duplicates_are_kept_not_corrected() -> None:
    """TX prints three classes under both Wholesale and Professional Services. (An earlier version of
    this test asserted "ElectricalEquipmentDistributors" as the carrier's own: it was the parser's.)"""
    got = labels(TX)
    for name in (
        "Clothing Distributors",
        "Electrical Equipment Distributors",
        "Janitorial Supplies Distributors",
    ):
        assert got.count(name) == 2, name


def test_a_tightly_kerned_name_is_read_as_words() -> None:
    """Words set apart by an offset and no space glyph (ADR 0042). In AL/MS this was the class's only
    label, so the class matched no query in two states."""
    assert "Custom Computer Programming" in labels("state_appetite_guide_al_ms.pdf")
    every = [x for name in GUIDES for x in labels(name)]
    assert not [x for x in every if "&" in x and " & " not in x]  # "Sound&Communication"
    for joined in ("CustomComputerProgramming", "ElectricalEquipmentDistributors"):
        assert joined not in every


def test_bullets_and_codes_are_never_part_of_a_label() -> None:
    for name in ("state_appetite_guide_ca.pdf", "state_appetite_guide_fl.pdf"):
        assert not [x for x in labels(name) if x[:1] in "•0123456789"], name
    assert "Application Service Providers" in labels("state_appetite_guide_fl.pdf")


def test_a_stated_class_code_is_never_stored() -> None:
    """FL prints a 5-digit code beside each class, of no named system: a code without a system is
    meaningless, and naming one would be a NAICS or NCCI guess (owner ruling 2026-12-08)."""
    fl = labels("state_appetite_guide_fl.pdf")
    assert not [x for x in fl if any(t.isdigit() and len(t) == 5 for t in x.split())]


def test_a_note_in_the_list_is_not_a_class() -> None:
    assert not [x for x in labels("state_appetite_guide_fl.pdf") if "over 100" in x]


def test_a_list_whose_classes_cannot_be_told_apart_is_not_read_and_says_so() -> None:
    _, a = read(UNSEGMENTABLE)
    assert a.class_list is None
    assert "class_list_unsegmentable" in a.report.codes()
    rows, _ = drafts(UNSEGMENTABLE)
    assert rows == []


def test_a_document_without_a_lob_scope_sentence_produces_no_rows() -> None:
    """The list page alone, without page 1's sentence naming the lines: no line, so no row."""
    doc, _ = read(TX)
    assert analyse(only(doc, {2})).class_list is None


def test_an_unmapped_line_heading_gives_no_row_and_a_finding() -> None:
    _, a = read(TX)
    assert a.class_list is not None
    odd = replace(a, class_list=replace(a.class_list, lob_labels=(*LINES, "Fictional Line")))
    rows, skipped = drafts(TX, odd)
    assert "Fictional Line" in skipped and {d.lob_code for d in rows} == {"BOP", "WC", "AUTO"}


def test_the_class_lists_are_the_ones_approved() -> None:
    check_golden("hartford_class_list", {name: labels(name) for name in GUIDES})


CA = "state_appetite_guide_ca.pdf"
EXCL = "Excl General Liability"


def test_a_restriction_in_a_class_label_is_split_from_its_name() -> None:
    """CA prints "Floor Covering Stores (Excl General Liability)". The class is the name a producer
    asks for; the restriction is a condition; the printed label is kept (ADR 0043, owner ruling)."""
    (item,) = [i for i in class_list(CA).items if i.label == "Floor Covering Stores"]
    assert (item.restriction, item.printed) == (EXCL, f"Floor Covering Stores ({EXCL})")
    assert not [x for x in labels(CA) if "(" in x]


def test_a_class_lists_restriction_travels_on_all_three_lines() -> None:
    """Printed on the class, not on a line (owner ruling 2026-12-08; docs/verify.md asks whether
    General Liability touches BOP only)."""
    got = [d for d in drafts(CA)[0] if d.class_label == "Floor Covering Stores"]
    assert sorted(d.lob_code for d in got) == ["AUTO", "BOP", "WC"]
    assert {(d.restriction, d.printed_label) for d in got} == {
        (EXCL, f"Floor Covering Stores ({EXCL})")
    }


def test_a_class_without_a_restriction_carries_none() -> None:
    assert {d.restriction for d in drafts(TX)[0]} == {None}
