"""A column of codes beside a headed column of names: the names are the class (ADR 0061).

The layout: "Heading | Description | Code | marks". The column nearest the marks holds only codes (an
industry code such as a SIC code); the column left of it, under its own header cell, holds what each row
is. The class is the name; the code stays in the row's text under its own header ("Code 1234"), never
in its identity. Fail-safe: a code column with any word that is not a code, or a name column with no
header cell, leaves the table exactly as it was read before.
Abstract tables only: nothing here is a claim about any carrier (CLAUDE.md section 8).
"""

from dataclasses import replace

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from core.models.blocks import Page
from tests.unit.pdf_builders import COLS, GREEN, ROW_DY, ROW_Y0, Spec, doc, page, word

pytestmark = pytest.mark.unit
NAMES = ["Item 1", "Item 2", "Item 3", "Item 4", "Item 5", "Item 6"]
CODES = ["1234", "5678", "1234", "9012", "3456", "7890"]  # a code may repeat: it is not the class
HEAD_Y = ROW_Y0 - 40.0  # the column headers' line in pdf_builders
CODE_X, SEG_X = 200.0, 15.0


def y_of(row: int) -> float:
    return ROW_Y0 + ROW_DY * row


def coded_page(
    codes: list[str] = CODES,
    name_header: bool = True,
    segments: list[str] | None = None,
    code_x: dict[int, float] | None = None,
) -> Page:
    """Names at x=60 (the builder's row labels), codes at x=200, marks from x=300; header cells on the
    column headers' line. `segments` prints a group name on EVERY row, at x=15, under its own header."""
    spec = Spec(rows=NAMES, cols=COLS, marks={(r, c): GREEN for r in range(6) for c in range(3)})
    p = page(1, spec)
    words = [word("Code", CODE_X - 5, HEAD_Y, 30.0, 10.0)]
    if name_header:
        words.append(word("Description", 60.0, HEAD_Y, 60.0, 10.0))
    for r, code in enumerate(codes):
        words.append(word(code, (code_x or {}).get(r, CODE_X), y_of(r) - 6, 6.0 * len(code), 12.0))
    if segments:
        words.append(word("Heading", SEG_X, HEAD_Y, 40.0, 10.0))
        words += [word(s, SEG_X, y_of(r) - 6, 40.0, 10.0) for r, s in enumerate(segments)]
    return replace(p, words=p.words + tuple(words))


def rows_of(p: Page):  # type: ignore[no-untyped-def]
    a = analyse(doc(p))
    assert a.report.codes("error") == [], a.report.codes("error")
    return a, a.matrices[0].rows


def test_the_names_beside_a_column_of_codes_are_the_class_and_the_code_is_kept() -> None:
    _, rows = rows_of(coded_page())
    assert [r.label for r in rows] == NAMES
    assert [r.code for r in rows] == [f"Code {c}" for c in CODES]


def test_the_code_is_in_every_statement_text_after_the_class() -> None:
    a, _ = rows_of(coded_page())
    texts = {(s.row, s.col): s.text for _, ss in a.statements for s in ss}
    assert texts[(1, 0)].startswith("Sample Table - Item 2 - Code 5678 - Column A: ")
    assert all(s.row_label == NAMES[s.row] for _, ss in a.statements for s in ss)


def test_a_wider_code_that_starts_left_of_the_column_is_still_its_rows_code() -> None:
    codes = [*CODES[:2], "(1234; 5678)", *CODES[3:]]
    _, rows = rows_of(coded_page(codes, code_x={2: CODE_X - 12.0}))
    assert rows[2].label == "Item 3" and rows[2].code == "Code (1234; 5678)"


def test_a_name_wrapped_onto_a_second_line_is_one_name_not_a_note() -> None:
    p = coded_page()
    second = word("Part Two", 60.0, y_of(1) + 5, 50.0, 8.0)  # under "Item 2", inside its row
    _, rows = rows_of(replace(p, words=p.words + (second,)))
    assert rows[1].label == "Item 2 Part Two" and rows[1].detail == ""


def test_a_code_column_with_a_word_in_it_is_read_as_before() -> None:
    codes = [*CODES[:3], "Other", *CODES[4:]]
    _, rows = rows_of(coded_page(codes))
    assert [r.label for r in rows] == codes  # the nearest column is still the label
    assert all(r.code == "" for r in rows)


def test_a_name_column_without_a_header_cell_is_read_as_before() -> None:
    _, rows = rows_of(coded_page(name_header=False))
    assert [r.label for r in rows] == CODES and all(r.code == "" for r in rows)


def test_a_group_printed_on_every_row_is_read_as_the_rows_segment() -> None:
    segs = ["Group A", "Group A", "Group A", "Group B", "Group B", "Group C"]
    _, rows = rows_of(coded_page(segments=segs))
    assert [r.section for r in rows] == segs
    assert [r.label for r in rows] == NAMES


def test_the_class_is_the_identity_and_the_code_never_is() -> None:
    d = doc(coded_page())
    a = analyse(d)
    chunks = [
        c
        for c in chunk_document(d, a, ChunkConfig("carrier_published"))
        if c.chunk_kind == "table_row"
    ]
    assert [c.stable_path.rsplit("key:", 1)[1] for c in chunks] == [
        f"item-{i}" for i in range(1, 7)
    ]
    assert not any(code in c.stable_path + c.slot_key for c in chunks for code in CODES)
    assert "Code 1234" in chunks[0].text
