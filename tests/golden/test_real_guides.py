"""Golden tests on REAL carrier guides (fetched by ops/fetch_samples.py, never committed).

The expected statements live in tests/golden/expected/*.json. A change to the parser, the legend
reader or the table rebuild shows up as a diff there, and a person approves it by committing the
new file (GOLDEN_UPDATE=1 rewrites it). Row and cell spot checks below were compared by eye with
the rendered pages on 2026-12-03.
"""

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import Analysis, analyse
from core.chunking.legend import discover_legend
from core.chunking.marks import group_marks
from core.chunking.pipeline import read_pdf
from core.models.blocks import Page, ParsedDocument

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
SAMPLES = HERE.parent / "fixtures" / "samples"
MANIFEST = json.loads((HERE / "samples.json").read_text())
CHUBB, TRAVELERS = (
    "chubb-small-business-appetite-guide-2024.pdf",
    "travelers-select-accounts-appetite-guide.pdf",
)
CNA, AMTRUST, BIBERK = (
    "cna-small-business-2026-appetite-guide.pdf",
    "amtrust-small-business-appetite-guide-mkt6404.pdf",
    "biberk-appetite-guide-commercial-lines-2021.pdf",
)


def sample(name: str) -> bytes:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == MANIFEST[name]["sha256"], (
        "a new edition: review the goldens"
    )
    return data


@pytest.fixture(scope="module")
def chubb() -> tuple[ParsedDocument, Analysis]:
    return read_pdf(sample(CHUBB))


@pytest.fixture(scope="module")
def travelers() -> tuple[ParsedDocument, Analysis]:
    return read_pdf(sample(TRAVELERS))


def statements(a: Analysis, pages: set[int] | None = None) -> list[list[object]]:
    return sorted(
        [s.page, s.row_label, s.column_label, s.meaning, list(s.modifiers)]
        for m, ss in a.statements
        for s in ss
        if pages is None or m.page in pages
    )


def check_golden(name: str, got: object) -> None:
    path = HERE / "expected" / f"{name}.json"
    if os.environ.get("GOLDEN_UPDATE") or not path.exists():
        path.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(path.read_text()) == got, (
        f"{name}: the parse changed. Review the diff and commit it."
    )


def only(doc: ParsedDocument, pages: set[int]) -> ParsedDocument:
    return replace(doc, pages=tuple(p for p in doc.pages if p.number in pages))


def without_legend(page: Page) -> Page:
    legend, _ = discover_legend(page, group_marks(page))
    assert legend is not None
    swatches = [e.box for e in legend.entries]
    words = tuple(w for w in page.words if not any(w.box.overlaps(b) for b in legend.text_boxes))
    shapes = tuple(s for s in page.shapes if not any(s.box.overlaps(b) for b in swatches))
    return replace(page, words=words, shapes=shapes)


# ---- Chubb: colour squares, rotated headers, a footnote that hedges every row -----------------


def test_chubb_every_one_of_the_594_cells_becomes_a_statement(chubb) -> None:  # type: ignore[no-untyped-def]
    _, a = chubb
    r = a.report
    assert (r.pages, r.tables, r.quarantined, r.statements) == (2, 2, 0, 594)
    assert r.codes("error") == [] and r.coverage == pytest.approx(1.0)
    assert r.codes("warn") == ["render_override"]  # two squares the vector data gets wrong
    check_golden("chubb", statements(a))


def test_chubb_rows_match_the_rendered_page(chubb) -> None:  # type: ignore[no-untyped-def]
    _, a = chubb
    by = {(s.page, s.row_label, s.column_label): s.meaning for _, ss in a.statements for s in ss}
    col = next(
        s.column_label
        for _, ss in a.statements
        for s in ss
        if s.column_label.startswith("Employment")
    )
    assert by[(1, "Real Estate Agents", col)] == "Limited or No App"
    assert by[(1, "Lawyers", col)] == "Contact your underwriter"
    assert by[(1, "Lawyers", "Chubb BOP & GL")] == "Strong Appetite"


def test_chubb_the_hedge_about_states_travels_with_every_row(chubb) -> None:  # type: ignore[no-untyped-def]
    d, a = chubb
    rows = [
        c
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]
    assert len(rows) == 66
    assert all(
        "Appetite differs in CA, FL & NY" in c.text for c in rows
    )  # a matrix that is NOT per state


def test_chubb_the_two_cells_the_vector_data_gets_wrong_are_corrected_from_the_page(chubb) -> None:  # type: ignore[no-untyped-def]
    """Chubb lays an image over some squares. A reader sees orange for Electronics Shops / Umbrella
    and red for Art / Umbrella (page 2); the vector data says green and orange. Checked by eye."""
    _, a = chubb
    by = {(s.page, s.row_label, s.column_label): s.meaning for _, ss in a.statements for s in ss}
    assert (
        by[(1, "Electronics Shops", "Umbrella")] == "Qualified - Each Risk Considered On its Merits"
    )
    assert by[(2, "Art", "Umbrella")] == "Limited or No App"
    notes = [f.message for f in a.report.findings if f.code == "render_override"]
    assert len(notes) == 2  # one per page: each names the one cell it corrected
    assert "Electronics Shops / Umbrella" in notes[0] and "Art / Umbrella" in notes[1]


def test_chubb_the_e_and_o_plus_is_an_image_and_is_read_from_the_rendered_page(chubb) -> None:  # type: ignore[no-untyped-def]
    _, a = chubb
    plus = sorted(
        (s.page, s.row_label)
        for _, ss in a.statements
        for s in ss
        if "Indicates E&O" in s.modifiers
    )
    assert plus == [
        (1, "Advertising & PR"),
        (1, "Business Consultants"),
        (1, "Event Planners"),
        (1, "Photographers/Videographers"),
        (1, "Printers/Publishers"),
        (1, "Website Design"),
        (2, "Commercial Janitorial"),
        (2, "Logistics, including Freight Forwarders"),
        (2, "Professional & Trade Associations"),
    ]
    assert all(
        s.column_label.startswith("Cyber") for _, ss in a.statements for s in ss if s.modifiers
    )
    assert "legend_glyph_unused" not in a.report.codes("warn")


def test_chubb_without_its_legend_the_matrix_is_quarantined_and_indexes_nothing(chubb) -> None:  # type: ignore[no-untyped-def]
    d, _ = chubb
    broken = ParsedDocument((without_legend(d.pages[0]),), d.parser, d.parser_version)
    a = analyse(broken)
    assert (
        a.report.quarantined == 1
        and "no_legend" in a.report.codes("error")
        and a.report.statements == 0
    )
    chunks = chunk_document(broken, a, ChunkConfig("carrier_published"))
    assert not any(c.chunk_kind == "table_row" for c in chunks)


# ---- Travelers: icons, a table over three pages, notes beside the marks ------------------------


def test_travelers_contractors_spans_three_pages_with_one_set_of_columns(travelers) -> None:  # type: ignore[no-untyped-def]
    _, a = travelers
    parts = [m for m in a.matrices if m.page in (10, 11, 12)]
    assert [len(m.rows) for m in parts] == [15, 17, 18]
    assert len({m.columns for m in parts}) == 1 and parts[0].columns == (
        "BOP/ PKG*",
        "COMM AUTO",
        "WC",
        "UMB",
    )
    assert not any(m.is_quarantined for m in parts)
    check_golden("travelers_contractors", statements(a, {10, 11, 12}))


def test_travelers_rows_match_the_rendered_page(travelers) -> None:  # type: ignore[no-untyped-def]
    _, a = travelers
    by: dict[tuple[str, str], str] = {}
    for _, ss in a.statements:
        for s in ss:
            if s.page == 10:
                by[(s.row_label, s.column_label)] = s.meaning
    assert {by[("Air Conditioning", c)] for c in ("BOP/ PKG*", "COMM AUTO", "WC", "UMB")} == {
        "JUST RIGHT"
    }
    assert {by[("Boiler Inspection, Installation, Cleaning", c)] for c in ("BOP/ PKG*", "WC")} == {
        "IT'S NOT YOU; IT'S US"
    }
    assert by[("Carpenters - Interior Carpentry", "COMM AUTO")] == "JUST RIGHT"
    assert by[("Carpenters - Interior Carpentry", "BOP/ PKG*")] == "DEFINITELY MAYBE"


def test_travelers_row_notes_and_the_table_caveat_are_kept(travelers) -> None:  # type: ignore[no-untyped-def]
    d, a = travelers
    chunks = chunk_document(d, a, ChunkConfig("carrier_published"))
    row = next(c for c in chunks if c.chunk_kind == "table_row" and "Awning Installation" in c.text)
    assert "No tent installation or sales" in row.text and "Table note:" in row.text


def test_travelers_whole_guide_report_is_pinned(travelers) -> None:  # type: ignore[no-untyped-def]
    _, a = travelers
    r = a.report
    assert (r.pages, r.tables, r.quarantined, r.statements) == (60, 36, 0, 1888)
    trusted = {m.page for m in a.matrices if not m.is_quarantined}
    # where a table is trusted, the rendered page agrees with the vector data everywhere
    assert not [f for f in r.findings if f.code == "render_override" and f.page in trusted]
    assert "mark_accounting" not in r.codes("error") and r.coverage >= 0.9
    assert 1 not in trusted and 4 not in trusted  # a cover picture and an icon index are not tables
    assert "page_without_text" in r.codes(
        "warn"
    )  # the cover is an image: this parser cannot read it


def test_travelers_a_page_whose_legend_is_missing_uses_the_nearest_earlier_one(travelers) -> None:  # type: ignore[no-untyped-def]
    d, _ = travelers
    p10, p11 = (next(p for p in d.pages if p.number == n) for n in (10, 11))
    a = analyse(ParsedDocument((p10, without_legend(p11)), d.parser, d.parser_version))
    second = next(m for m in a.matrices if m.page == 11)
    assert second.legend_page == 10 and not second.is_quarantined
    assert "legend_from_other_page" in a.report.codes("info")


def test_the_same_guide_always_chunks_to_the_same_identity(travelers) -> None:  # type: ignore[no-untyped-def]
    d, a = travelers
    one = chunk_document(d, a, ChunkConfig("carrier_published"))
    two = chunk_document(d, analyse(d), ChunkConfig("carrier_published"))
    assert [c.chunk_hash for c in one] == [c.chunk_hash for c in two]
    assert len({c.slot_key for c in one}) == len(one)  # no two chunks compete for a slot


def test_travelers_continued_pages_keep_the_same_section_key(travelers) -> None:  # type: ignore[no-untyped-def]
    d, a = travelers
    paths = {
        c.stable_path
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    }
    assert not any("continued" in p.lower() for p in paths)


# ---- AmTrust: coloured "■" TEXT glyphs, a swatch legend ----------------------------------------
@pytest.fixture(scope="module")
def amtrust() -> tuple[ParsedDocument, Analysis]:
    return read_pdf(sample(AMTRUST))


@pytest.fixture(scope="module")
def cna() -> tuple[ParsedDocument, Analysis]:
    return read_pdf(sample(CNA))


@pytest.fixture(scope="module")
def biberk() -> tuple[ParsedDocument, Analysis]:
    return read_pdf(sample(BIBERK))


def test_amtrust_every_one_of_the_504_glyph_cells_is_a_statement(amtrust) -> None:  # type: ignore[no-untyped-def]
    _, a = amtrust
    r = a.report
    assert (r.pages, r.tables, r.quarantined, r.statements) == (
        4,
        4,
        0,
        504,
    )  # 504 counted from the raw glyphs
    assert r.codes("error") == [] and r.coverage == pytest.approx(1.0)
    check_golden("amtrust", statements(a))


def test_amtrust_rows_match_the_rendered_page(amtrust) -> None:  # type: ignore[no-untyped-def]
    _, a = amtrust
    by = {(s.page, s.row_label, s.column_label): s.meaning for _, ss in a.statements for s in ss}
    assert by[(1, "Lawyers Office", "EPLI")] == "Ineligible or Not Available at this time"
    assert by[(1, "Lawyers Office", "BOP")] == "Preferred"
    assert by[(1, "Engineers or Architects*", "WC")] == "Eligible"


# ---- CNA: a font check-mark glyph, a text key, rotated headers ---------------------------------
def test_cna_all_272_cells_are_read_with_the_meaning_from_the_text_key(cna) -> None:  # type: ignore[no-untyped-def]
    _, a = cna
    r = a.report
    assert (
        (r.pages, r.tables, r.quarantined, r.statements)
        == (
            3,
            3,
            0,
            272,
        )
    )  # 243 check marks + 22 X + 6 * + 1 cell marked both * and a check; and 272 = 68 rows x 4 columns
    assert r.codes("error") == []
    meanings = {s.meaning for _, ss in a.statements for s in ss}
    assert meanings == {
        "Actively written - within appetite",
        "Potential P&C program capability - subject to underwriting criteria",
        "Selectively or not written",
        # the one cell the guide marks twice: both are reported, neither is chosen
        "Both marks are shown: Potential P&C program capability - subject to underwriting criteria; "
        "Actively written - within appetite",
    }
    assert a.matrices[0].columns == ("BOP", "AUTO+", "WORKERS' COMP", "UMBRELLA")
    check_golden("cna", statements(a))


def test_cna_a_key_on_page_one_governs_pages_two_and_three(cna) -> None:  # type: ignore[no-untyped-def]
    _, a = cna
    assert [m.legend_page for m in a.matrices] == [1, 1, 1]
    assert sum(f.code == "legend_from_other_page" for f in a.report.findings) == 2


# ---- biBERK: letters, a one-line key, group headings, a notes column ---------------------------
def test_biberk_all_1603_letter_cells_are_read(biberk) -> None:  # type: ignore[no-untyped-def]
    _, a = biberk
    r = a.report
    assert (r.pages, r.tables, r.quarantined, r.statements) == (
        15,
        15,
        0,
        1603,
    )  # counted from the raw letters
    assert r.codes("error") == [] and r.coverage >= 0.99
    assert {s.meaning for _, ss in a.statements for s in ss} == {
        "Yes",
        "No",
        "Maybe",
        "Not Applicable to Industry",
    }
    check_golden("biberk", statements(a))


def test_biberk_rows_notes_and_sections_match_the_page(biberk) -> None:  # type: ignore[no-untyped-def]
    _, a = biberk
    m, st = next((m, ss) for m, ss in a.statements if m.page == 3)
    row = {r.label: r for r in m.rows}
    cells = {(s.row_label, s.column_label[:8]): s.meaning for s in st}
    assert cells[("Roofing", "Workers'")] == "Maybe" and cells[("Roofing", "General ")] == "Yes"
    assert (
        cells[("Colleges/Schools", "Professi")] == "Maybe"
        and cells[("After School Enrichment", "General ")] == "No"
    )
    assert row["Colleges/Schools"].note == "PL-Referrals"
    assert (
        "WC available: AZ, ND, NV, OH, WA, WY only" in row["Roofing"].note
    )  # this row's own state note
    assert row["After School Enrichment"].section.startswith(
        "EDUCATION & PUBLIC WORKS/ORGANIZATIONS"
    )
    assert not m.footnotes  # a row's note is never applied to the whole table


def test_biberk_real_row_notes_are_untouched_by_the_notes_zone_rules(biberk) -> None:  # type: ignore[no-untyped-def]
    """A notes column under the rules is still read (ADR 0024 addendum 2026-12-12): 168 statements."""
    _, a = biberk
    texts = [s.text for _, ss in a.statements for s in ss]
    assert sum("Row note" in t for t in texts) == 168
    assert any("WC not eligible: FL, IL, ME, NH, NV, VA" in t for t in texts)


def test_travelers_the_header_caveats_last_line_is_not_a_row_note(travelers) -> None:  # type: ignore[no-untyped-def]
    _, a = travelers
    texts = [s.text for _, ss in a.statements for s in ss]
    assert not any(t.endswith("Row note: for this class of business.") for t in texts)
