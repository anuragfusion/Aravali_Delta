"""Where a note applies (ADR 0046): the document's "*" line is a row's condition only when it is about
this row. A note about another line is never this row's condition; a star nobody can resolve is
`ambiguous`, shown and never dropped, never guessed. Fictitious text, no carrier named: the shape of
a note decides, never who printed it."""

import re
from pathlib import Path

import pytest

from core.enrichment.note_scope import (
    StarLine,
    disclaimer_texts,
    lobs_named,
    note_scope,
)

pytestmark = pytest.mark.unit
NAMES_OTHER = StarLine("*Agents can also quote monoline GL coverage for these classes.")
NAMES_BOP = StarLine("*BOP not available in: AK, TX.", ("US-AK", "US-TX"))
NAMES_NONE = StarLine("*Subject to state guidelines.")


def test_a_note_naming_this_line_is_this_rows_condition_with_its_states() -> None:
    s = note_scope("BOP", frozenset({"BOP", "WC"}), [NAMES_BOP])
    assert s.note == NAMES_BOP and s.unresolved is None


def test_a_note_naming_another_line_is_never_this_rows_condition() -> None:
    s = note_scope("WC", frozenset({"BOP", "WC"}), [NAMES_BOP])
    assert s.note is None and s.unresolved is None  # the BOP row of the same class carries it


def test_a_note_naming_a_line_nobody_has_a_row_for_is_pending_for_that_line() -> None:
    """Row 11: the note is a real fact about GL, and no row exists for GL. It is shown, with its
    target, and it is not a condition on the BOP row."""
    s = note_scope("BOP", frozenset({"BOP", "PKG"}), [NAMES_OTHER])
    assert s.note is None
    assert s.unresolved is not None
    assert (s.unresolved.kind, s.unresolved.target_lob) == ("note_names_another_line", "GL")
    assert s.unresolved.text == NAMES_OTHER.text


def test_a_note_that_names_no_line_is_this_classes_condition_on_every_line() -> None:
    """The star is on the class label and the document put it there; no inference about which line a
    construction guideline "really" touches (owner ruling 2026-12-09)."""
    for lob in ("BOP", "CYBER", "WC"):
        assert note_scope(lob, frozenset({"BOP", "CYBER", "WC"}), [NAMES_NONE]).note == NAMES_NONE


def test_a_star_with_no_star_line_is_ambiguous_never_the_table_notes() -> None:
    s = note_scope("BOP", frozenset({"BOP"}), [])
    assert s.note is None and s.unresolved is not None
    assert s.unresolved.kind == "star_without_note"


def test_several_star_lines_are_ambiguous_never_joined() -> None:
    s = note_scope("BOP", frozenset({"BOP"}), [NAMES_BOP, NAMES_NONE])
    assert s.note is None and s.unresolved is not None
    assert s.unresolved.kind == "several_star_notes"
    assert NAMES_BOP.text in s.unresolved.text and NAMES_NONE.text in s.unresolved.text


def test_ambiguous_is_shown_never_dropped() -> None:
    """The invariant: for every input, a note ends as exactly one of: this row's condition, another
    row's (named), or unresolved. It never ends as nothing without a row to carry it."""
    chunk_lobs = frozenset({"BOP", "PKG"})
    for lines in ([], [NAMES_BOP], [NAMES_OTHER], [NAMES_NONE], [NAMES_BOP, NAMES_NONE]):
        for lob in sorted(chunk_lobs):
            s = note_scope(lob, chunk_lobs, lines)
            carried_elsewhere = (
                bool(lines)
                and len(lines) == 1
                and any(code in chunk_lobs and code != lob for code in lobs_named(lines[0].text))
                and lob not in lobs_named(lines[0].text)
            )
            assert s.note or s.unresolved or carried_elsewhere, (lob, lines)


def test_lines_are_named_by_code_or_by_the_name_the_guide_would_print() -> None:
    assert lobs_named("Quote monoline GL for these") == frozenset({"GL"})
    assert lobs_named("general liability and workers' compensation") == frozenset({"GL", "WC"})
    assert lobs_named("Subject to state construction defect guidelines") == frozenset()
    assert lobs_named("Ready to go") == frozenset()  # "go", not a line


def test_a_note_on_every_row_of_a_document_is_a_disclaimer_not_a_condition() -> None:
    every = [
        ("Class-1", "Varies by state"),
        ("Class-2", "Varies by state"),
        ("Class-1", "Varies by state"),
    ]
    assert disclaimer_texts(every) == frozenset({"Varies by state"})


def test_a_note_on_some_rows_is_a_condition_because_it_tells_rows_apart() -> None:
    some = [("Class-1", "Varies by state"), ("Class-2", None), ("Class-3", "Varies by state")]
    assert disclaimer_texts(some) == frozenset()


def test_one_class_cannot_show_a_note_is_on_every_row_so_it_stays_a_condition() -> None:
    assert (
        disclaimer_texts([("Class-1", "Varies by state"), ("Class-1", "Varies by state")])
        == frozenset()
    )


def test_note_scope_names_no_carrier() -> None:
    """The format's shape decides, not the carrier: no carrier name in the module (owner ruling
    2026-12-09; 27 carriers are coming)."""
    src = Path("core/enrichment/note_scope.py").read_text()
    assert not re.search(r"hartford|chubb|travelers|amtrust|biberk|\bcna\b", src, re.I)
