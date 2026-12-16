"""Penn National's Commercial Lines eligible class guide (the 80-page "Eligible Classifications" grid),
read from the real file (ADR 0065).

The grid: "Class Description | GL Class | GL | BOP | Prop | Auto | WC", one GL class code per row. The
legend, bottom right of the odd pages, is printed as coloured bullets, each starting its own line:
a green bullet "Target classes with minimal or no underwriting referral needed", an amber bullet
"Additional underwriting information required to determine eligibility", a white bullet on a red cell
"Not a desirable class", and a text key "N/A: Not Available for line of business indicated" whose
cells print "NA". Pages 8, 17, 23, 32, 42 and 52 compared cell by cell with the rendered page on
2026-12-16 (T target, A additional underwriting, N not desirable, X not available; GL BOP Prop Auto WC).
"""

from collections import Counter

import pytest

from core.chunking.pipeline import read_pdf
from core.enrichment.appetite_rows import level_for
from core.enrichment.wording import LOBS, column_key
from tests.golden.test_real_guides import sample

pytestmark = pytest.mark.golden
GUIDE = "penn-national-eligible-class-guide.pdf"
TARGET = "Target classes with minimal or no underwriting referral needed"
REVIEW = "Additional underwriting information required to determine eligibility"
NOT_DESIRABLE = "Not a desirable class"
NOT_AVAILABLE = "Not Available for line of business indicated"
SHORT = {TARGET: "T", REVIEW: "A", NOT_DESIRABLE: "N", NOT_AVAILABLE: "X"}
COLUMNS = ("GL", "BOP", "Prop", "Auto", "WC")
BY_EYE = {  # page: (GL class code, class as printed, marks in column order; "?" = not read)
    8: [("10140", "Beverage Distributors - Alcoholic Other than Beer", "AXTTT"),
        ("10160", "Billiard or Pool Halls", "AXATT"),
        ("91200", "Blacksmithing", "TXTTN"),
        ("10101", "Boat Dealers", "AXAAN"),
        ("18437", "Bone, Horn and Ivory Products - Retail Only", "TTTTT")],
    17: [("91587", "Contractors - Subcontracted Work - In Connection with Pipeline (Other than Oil or Gas) "
          "or Communication or Power Line Construction, Reconstruction or Repair", "TXANA"),
         ("91590", "Contractors Permanent Yards - Maintenance or Storage of Equipment or Material", "TXTAT"),
         ("41680", "Convents or Monasteries", "TXATT")],
    23: [("53147", "Fire Extinguishers Mfg.", "AXNTA"),
         ("12707", "Fire Protection Equipment Dealers and Distributors", "AXATN"),
         ("43760", "Fishing Ponds or Lakes - Commercially Operated", "TXATN"),
         ("43822", "Forestry Service", "TXATN"),
         ("53403", "Forging Work", "TXNTT")],
    32: [("16901", "Limited Cooking Restaurants - Fast Food", "TTTTA"),
         ("16820", "Limited Cooking Restaurants - Drive-ins/Service in Car", "TXTTA"),
         ("66309", "Libraries", "TTTTT")],
    42: [("58397", "Prefabricated Building Mfg.", "T?ATT")],  # BOP prints "NA" over "BOP"
    52: [("49181", "Theaters - Drive-in", "T?TTT")],  # the same
}  # fmt: skip


@pytest.fixture(scope="module")
def guide():  # type: ignore[no-untyped-def]
    return read_pdf(sample(GUIDE))


def test_the_bullet_key_and_the_one_line_key_give_the_four_meanings(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    labels = {e.label for m in a.matrices if m.legend for e in m.legend.entries}
    assert labels == {TARGET, REVIEW, NOT_DESIRABLE, NOT_AVAILABLE}


def test_every_grid_page_is_read_and_every_row_has_its_class_and_code(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    assert len(a.matrices) == 54 and not [m.page for m in a.matrices if m.is_quarantined]
    assert {m.columns for m in a.matrices} == {COLUMNS}
    rows = [r for m in a.matrices for r in m.rows]
    assert len(rows) == 868 and all(r.label and r.code for r in rows)


def test_the_title_is_the_caption_of_every_page_and_no_row_has_a_group(guide) -> None:  # type: ignore[no-untyped-def]
    """The even pages print "Eligible Classifications" above the column headers, its first word where the
    class names start: the title, not a group heading (ADR 0065 addendum); the odd pages carry it."""
    _, a = guide
    assert {m.caption for m in a.matrices} == {"Eligible Classifications"}
    assert {r.section for m in a.matrices for r in m.rows} == {""}


def test_the_cells_compared_by_eye(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    for pg, expected in BY_EYE.items():
        m, ss = next((m, ss) for m, ss in a.statements if m.page == pg)
        for code, label, marks in expected:
            r = next(r for r in m.rows if r.label == label)
            assert code in r.code, (pg, label, r.code)
            got = {s.col: SHORT[s.meaning] for s in ss if s.row == r.index}
            assert "".join(got.get(c, "?") for c in range(5)) == marks, (pg, label)


def test_every_cell_is_read_but_the_two_that_print_another_word(guide) -> None:  # type: ignore[no-untyped-def]
    _, a = guide
    meanings = Counter(s.meaning for _, ss in a.statements for s in ss)
    assert meanings == {TARGET: 3140, REVIEW: 498, NOT_DESIRABLE: 112, NOT_AVAILABLE: 588}
    unread = [(m.page, m.columns[c]) for m in a.matrices for _, c in m.unread]
    assert sorted(unread) == [(42, "BOP"), (52, "BOP")]


def test_gl_is_a_line_prop_is_none_and_the_levels_are_the_owners(guide) -> None:  # type: ignore[no-untyped-def]
    assert LOBS.get(column_key("GL")) == ("GL",)
    assert LOBS.get(column_key("Prop")) is None  # no property line: its marks give no rows
    carrier = "Penn National Insurance"  # owner rulings 2026-12-16 (ADR 0065)
    assert [level_for(w, carrier)[0] for w in (TARGET, REVIEW, NOT_DESIRABLE, NOT_AVAILABLE)] == [
        "target", "restricted", "declined", "declined",
    ]  # fmt: skip
