"""The tables reader's point check (ADR 0058, T2): each cell the model names is checked on the page at
the box measured from its placed row label and its column header.

Synthetic geometry, fictitious labels ("Row one"), headers ("Column A") and wordings ("Yes", "Meaning
one"). Nothing here is a claim about any carrier's document.
"""

import pytest
from PIL import Image, ImageDraw

from core.chunking import cell_match, grid
from core.chunking.page_key import Key, PageKeys, document_keys
from core.chunking.render import PageImage
from core.chunking.signature import Signature
from core.chunking.tables_schema import ReadCell, ReadRow, ReadTable, TablesReading
from core.enrichment.grid_rows import KEY_INCOMPLETE, CellConfig, CellMeaning
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.table_cells import (
    HEADER_FOUND_TWICE,
    HEADER_NOT_FOUND,
    MARK_NOT_TEXT,
    NO_MARK_AT_CELL,
    NO_TOKEN,
    REASONS,
    ROW_NOT_A_CLASS,
    SAME_TOKEN,
    TEXT_NOT_A_KEY,
    TEXT_NOT_AT_CELL,
    TOKENS_DISAGREE,
    TextKeys,
    check_page,
    text_keys,
)
from core.models.blocks import Page, Shape, Word
from tests.unit.pdf_builders import square, word

pytestmark = pytest.mark.unit

RED, GREEN, BLUE = "d13239", "41ad49", "0058a4"
CFG = CellConfig(0.17, 0.02, None)
LABELS = ["Row one", "Row two"]
HEAD: list[Word] = [word("Column A", 185, 70, 30.0), word("Column B", 225, 70, 30.0)]
ROWS: list[Word] = [word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0)]


def _page(*extra: Word, shapes: tuple[Shape, ...] = (), head: list[Word] | None = None) -> Page:
    words = (HEAD if head is None else head) + ROWS + list(extra)
    return Page(1, 400.0, 600.0, tuple(words), shapes)


def _at(text: str, row: int, col: int, colour: str | None = None) -> Word:
    """A short word printed at the centre of cell (row, col): rows at y 105/125, columns at x 200/240."""
    return word(text, 198 + 40 * col, 101 + 20 * row, 5.0, 8.0, colour=colour)


def _reading(
    *cells: tuple[str, str, str | None, str | None], cols: list[str] | None = None
) -> TablesReading:
    rows: dict[str, list[ReadCell]] = {}
    for label, column, text, mark in cells:
        rows.setdefault(label, []).append(ReadCell(column=column, text=text, mark=mark))
    table = ReadTable(
        columns=cols or ["Column A", "Column B"],
        rows=[ReadRow(label=label, cells=c) for label, c in rows.items()],
    )
    return TablesReading(tables=[table])


def _legend(mark: str | None, wording: str, hint: bool = False) -> LegendCandidate:
    return LegendCandidate(1, "legend", mark, hint, wording, wording)


TEXT_KEY_WORDS = [word("Y=Yes", 40, 300, 40.0), word("N: No", 120, 300, 40.0)]
YN = [_legend("Y", "Yes"), _legend("N", "No")]


NO_KEYS, NO_TEXT = PageKeys(), TextKeys()


def _check(page: Page, reading: TablesReading, keys: PageKeys = NO_KEYS, text: TextKeys = NO_TEXT,
           labels: list[str] = LABELS) -> dict[tuple[str, str | None], tuple[str | None, str]]:  # fmt: skip
    got = check_page(page, None, reading, labels, keys, text, CFG)
    return {(c.label, c.header): (c.wording, c.reason) for c in got}


def _cells(got: tuple[CellMeaning, ...]) -> dict[tuple[str, str | None], tuple[str | None, str]]:
    return {(c.label, c.header): (c.wording, c.reason) for c in got}


# --- text keys -----------------------------------------------------------------------------------


def test_text_key_printed_with_equals_or_colon_is_a_key() -> None:
    got = text_keys([_page(*TEXT_KEY_WORDS)], YN)
    assert dict(got.keys) == {"y": "Yes", "n": "No"} and not got.refused
    split = [word("Y", 40, 300, 6.0), word("=", 48, 300, 6.0), word("Yes", 56, 300, 20.0)]
    assert dict(text_keys([_page(*split)], YN[:1]).keys) == {"y": "Yes"}


def test_text_key_whose_token_is_not_printed_before_the_wording_is_refused() -> None:
    """The model's mark alone never makes a key: "D" is not printed before "Decline" (a word "Target"
    is), and a wording printed alone has no token."""
    page = _page(word("Target", 40, 300, 30.0), word("Decline", 74, 300, 30.0),
                 word("Maybe", 40, 340, 30.0))  # fmt: skip
    got = text_keys([page], [_legend("D", "Decline"), _legend("M", "Maybe")])
    assert not got.keys
    assert dict(got.refused) == {"Decline": NO_TOKEN, "Maybe": NO_TOKEN}


def test_a_hint_mark_is_not_a_text_key() -> None:
    got = text_keys([_page(*TEXT_KEY_WORDS)], [_legend("green square", "Yes", hint=True)])
    assert not got.keys and dict(got.refused) == {"Yes": MARK_NOT_TEXT}


def test_a_mark_flagged_as_a_hint_is_a_text_key_when_the_page_prints_it_before_the_wording() -> (
    None
):
    # the legend check splits on spaces, so "Y=Yes" printed as one run flags the mark "Y" as a hint;
    # this module's own printed check is the proof (T5, 2026-12-16)
    got = text_keys([_page(*TEXT_KEY_WORDS)], [_legend("Y", "Yes", hint=True)])
    assert dict(got.keys) == {"y": "Yes"} and not got.refused


def test_several_keys_printed_in_one_run_are_each_a_text_key() -> None:
    page = _page(word("Key: Y=Yes N=No N/A=Not here", 40, 300, 160.0))
    legend = [_legend("Y", "Yes"), _legend("N", "No"), _legend("N/A", "Not here")]
    got = text_keys([page], legend)
    assert dict(got.keys) == {"y": "Yes", "n": "No", "n/a": "Not here"} and not got.refused


def test_a_key_inside_a_run_needs_a_separator() -> None:
    """Inside a longer run only "token=wording" counts: "No Y Yes" is prose, not a key."""
    page = _page(word("Key: Y Yes", 40, 300, 80.0))
    got = text_keys([page], [_legend("Y", "Yes")])
    assert not got.keys and dict(got.refused) == {"Yes": NO_TOKEN}


def test_one_token_for_two_wordings_is_refused() -> None:
    page = _page(word("Y=Yes", 40, 300, 40.0), word("Y = Always", 40, 340, 50.0))
    got = text_keys([page], [_legend("Y", "Yes"), _legend("Y", "Always")])
    assert not got.keys
    assert dict(got.refused) == {"Yes": SAME_TOKEN, "Always": SAME_TOKEN}


def test_one_wording_with_two_tokens_is_refused() -> None:
    page = _page(word("Y=Yes", 40, 300, 40.0), word("X=Yes", 40, 340, 40.0))
    got = text_keys([page], [_legend("Y", "Yes"), _legend("X", "Yes")])
    assert not got.keys and dict(got.refused) == {"Yes": TOKENS_DISAGREE}


# --- text cells ----------------------------------------------------------------------------------


def test_text_cell_matches_a_text_key() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), _at("N", 0, 1), _at("Y", 1, 1))
    text = text_keys([page], YN)
    got = _check(page, _reading(("Row one", "Column A", "Y", None), ("Row one", "Column B", "N", None),
                                ("Row two", "Column B", "Y", None)), text=text)  # fmt: skip
    assert got == {
        ("Row one", "Column A"): ("Yes", grid.OK),
        ("Row one", "Column B"): ("No", grid.OK),
        ("Row two", "Column B"): ("Yes", grid.OK),
    }


def test_text_cell_not_printed_at_its_box_is_refused() -> None:
    """The model says "Y" for Row two / Column A; "Y" is printed only at Row one / Column A."""
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    got = _check(page, _reading(("Row two", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row two", "Column A"): (None, TEXT_NOT_AT_CELL)}


def test_text_cell_with_no_text_key_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Q", 0, 0))
    got = _check(page, _reading(("Row one", "Column A", "Q", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): (None, TEXT_NOT_A_KEY)}


def test_coloured_letter_said_as_text_is_a_text_check() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0, colour=RED))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


# --- mark cells ----------------------------------------------------------------------------------


TOKEN_KEY = [word("•", 20, 300, 5.0, colour=RED), word("Meaning one", 30, 300, 70.0),
             word("•", 120, 300, 5.0, colour=GREEN), word("Meaning two", 130, 300, 70.0)]  # fmt: skip
NAMES = ["Meaning one", "Meaning two"]


def _token_page(*extra: Word, shapes: tuple[Shape, ...] = ()) -> Page:
    return _page(*TOKEN_KEY, _at("•", 0, 0, RED), _at("•", 0, 1, GREEN), _at("•", 1, 0, GREEN),
                 *extra, shapes=shapes)  # fmt: skip


MARKS = _reading(("Row one", "Column A", None, "red dot"), ("Row one", "Column B", None, "green dot"),
                 ("Row two", "Column A", None, "green dot"))  # fmt: skip
MARKED = {
    ("Row one", "Column A"): ("Meaning one", grid.OK),
    ("Row one", "Column B"): ("Meaning two", grid.OK),
    ("Row two", "Column A"): ("Meaning two", grid.OK),
}


def test_mark_cell_matched_to_the_measured_key() -> None:
    page = _token_page()
    assert _check(page, MARKS, keys=document_keys([(page, None)], NAMES)) == MARKED


def test_glyph_cell_matched_to_a_drawn_key_by_colour() -> None:
    """A coloured "■" printed in the cell against a key of drawn swatches (ADR 0058 cause 2): the
    colours are distinct, so colour alone names the key (cell_match, owner ruling 2)."""
    keys = PageKeys((Key("Meaning one", Signature(None, BLUE, 1.0), "swatch"),
                     Key("Meaning two", Signature(None, RED, 1.0), "swatch")))  # fmt: skip
    page = _page(_at("■", 0, 0, BLUE), _at("■", 0, 1, RED))
    got = _check(page, _reading(("Row one", "Column A", None, "blue"), ("Row one", "Column B", None, "red")), keys=keys)  # fmt: skip
    assert got == {("Row one", "Column A"): ("Meaning one", grid.OK),
                   ("Row one", "Column B"): ("Meaning two", grid.OK)}  # fmt: skip


def _drawn() -> tuple[Page, PageImage]:
    """A drawn key (one colour, inks 1.0 and 0.45) and one drawn cell inked 0.45 at Row one / Column A."""
    key = [(square(25 + 120 * i, 305, BLUE, 20.0), ink) for i, ink in enumerate([1.0, 0.45])]
    cell = (square(200, 105, BLUE, 16.0), 0.45)
    im = Image.new("RGB", (400, 600), "white")
    draw = ImageDraw.Draw(im)
    for s, ink in [*key, cell]:
        b = s.box
        draw.rectangle((b.x0, b.y0, b.x0 + round(b.w * ink) - 1, b.y1 - 1), fill="#" + BLUE)
    words = [word("Meaning one", 40, 300, 70.0), word("Meaning two", 160, 300, 70.0)]
    shapes = tuple(s for s, _ in [*key, cell])
    return _page(*words, shapes=shapes), PageImage(im, 400.0)


def test_drawn_mark_cell_matched_by_ink() -> None:
    page, img = _drawn()
    keys = document_keys([(page, img)], NAMES)
    got = _cells(
        check_page(
            page,
            img,
            _reading(("Row one", "Column A", None, "blue square")),
            LABELS,
            keys,
            NO_TEXT,
            CFG,
        )
    )
    assert got == {("Row one", "Column A"): ("Meaning two", grid.OK)}


def test_drawn_key_looks_incomplete_makes_a_drawn_hit_unknown() -> None:
    page, img = _drawn()
    keys = document_keys([(page, img)], NAMES)
    keys = PageKeys(keys.keys, keys.refused, drawn_incomplete=True)
    got = _cells(
        check_page(
            page,
            img,
            _reading(("Row one", "Column A", None, "blue square")),
            LABELS,
            keys,
            NO_TEXT,
            CFG,
        )
    )
    assert got == {("Row one", "Column A"): (None, KEY_INCOMPLETE)}


def test_logo_below_and_side_column_change_no_cell() -> None:
    """ADR 0058 cause 1: a coloured shape at the foot of the page and a side text column between the
    rows widened and split the mark-search table. At a measured point they are simply elsewhere."""
    logo = (square(200, 560, RED, 24.0), square(240, 560, GREEN, 24.0))
    side = [word("Side note", 320, 112, 60.0), word("more side text", 320, 132, 60.0)]
    page = _token_page(*side, shapes=logo)
    clean = _token_page()
    keys = document_keys([(page, None)], NAMES)
    assert _check(page, MARKS, keys=keys) == _check(clean, MARKS, keys=keys) == MARKED


def test_two_marks_in_one_box_are_refused() -> None:
    page = _token_page(word("•", 205, 101, 5.0, 8.0, colour=RED))
    keys = document_keys([(page, None)], NAMES)
    got = _check(page, MARKS, keys=keys)
    assert got[("Row one", "Column A")] == (None, grid.TWO_MARKS)


def test_no_mark_in_the_box_is_refused() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    got = _check(page, _reading(("Row two", "Column B", None, "green dot")), keys=keys)
    assert got == {("Row two", "Column B"): (None, NO_MARK_AT_CELL)}


def test_the_model_mark_description_is_never_used() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    a = _reading(("Row one", "Column A", None, "red dot"), ("Row two", "Column A", None, "red dot"))
    b = _reading(
        ("Row one", "Column A", None, "Meaning two"), ("Row two", "Column A", None, "blue")
    )
    assert _check(page, a, keys=keys) == _check(page, b, keys=keys)
    assert _check(page, a, keys=keys)[("Row two", "Column A")] == ("Meaning two", grid.OK)


def test_cell_evidence_names_the_boxes_and_the_signature() -> None:
    page = _token_page()
    keys = document_keys([(page, None)], NAMES)
    got = check_page(page, None, _reading(("Row one", "Column A", None, "x")), LABELS, keys,
                     TextKeys(), CFG)  # fmt: skip
    ev = dict(got[0].evidence)
    assert ev["cell_signature"] == f"•|{RED}|"
    assert {"cell_box", "label_box", "header_box"} <= ev.keys()


# --- headers and rows ----------------------------------------------------------------------------


def test_header_not_found_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    reading = _reading(("Row one", "Column Z", "Y", None), cols=["Column Z"])
    got = _check(page, reading, text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_NOT_FOUND)}


def test_header_found_twice_is_refused() -> None:
    # both copies on the header row's line: nothing measured says which is the column (T5, 2026-12-16:
    # a copy on another line, e.g. a title, is settled by the header row; see the next test)
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Column A", 300, 70, 30.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_FOUND_TWICE)}


TITLE = [word("Guide", 150, 20, 30.0), word("(Column A)", 185, 20, 50.0)]  # its own run, as parsed


def test_a_header_also_printed_in_a_title_is_the_copy_on_the_header_row() -> None:
    """A page title naming the column ("Guide (Column A)") is not the header: the copy on the line of
    the table's other headers is."""
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), *TITLE)
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_a_header_found_twice_with_no_other_header_to_settle_it_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), *TITLE)
    reading = _reading(("Row one", "Column A", "Y", None), cols=["Column A"])
    got = _check(page, reading, text=text_keys([page], YN))
    assert got == {("Row one", None): (None, HEADER_FOUND_TWICE)}


def test_header_below_the_table_is_not_its_header() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Column A", 300, 200, 30.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_header_printed_over_two_lines() -> None:
    head = [word("Column", 185, 58, 30.0), word("A", 195, 70, 8.0), HEAD[1]]
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), head=head)
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", "Column A"): ("Yes", grid.OK)}


def test_row_label_that_is_not_a_verified_class_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 1, 0))
    got = _check(page, _reading(("Row two", "Column A", "Y", None)), text=text_keys([page], YN),
                 labels=["Row one"])  # fmt: skip
    assert got == {("Row two", None): (None, ROW_NOT_A_CLASS)}


def test_row_label_printed_twice_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0), word("Row one", 40, 400, 50.0))
    got = _check(page, _reading(("Row one", "Column A", "Y", None)), text=text_keys([page], YN))
    assert got == {("Row one", None): (None, grid.LABEL_FOUND_TWICE)}


def test_row_label_not_printed_is_refused() -> None:
    page = _page(*TEXT_KEY_WORDS, _at("Y", 0, 0))
    got = _check(page, _reading(("Row three", "Column A", "Y", None)), text=text_keys([page], YN),
                 labels=[*LABELS, "Row three"])  # fmt: skip
    assert got == {("Row three", None): (None, grid.LABEL_NOT_PLACED)}


def test_empty_reading_gives_no_cells() -> None:
    assert check_page(_page(), None, TablesReading(), LABELS, PageKeys(), TextKeys(), CFG) == ()


def test_reasons_are_exported_once() -> None:
    assert len(REASONS) == len(set(REASONS))
    assert {HEADER_NOT_FOUND, HEADER_FOUND_TWICE, ROW_NOT_A_CLASS, TEXT_NOT_AT_CELL, TEXT_NOT_A_KEY,
            NO_MARK_AT_CELL} <= set(REASONS)  # fmt: skip
    assert not set(REASONS) & set(cell_match.REASONS)
