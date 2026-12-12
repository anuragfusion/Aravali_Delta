"""A matrix row's own note (ADR 0046 addendum 2026-12-12): where it applies is decided by the shape of
the note against the row's own columns, and it never changes a verdict. In-memory, fictitious
classes and notes ("class-a", "note-x"); no carrier is named."""

from dataclasses import replace

import pytest

from core.db.repositories.appetite import row_conditions
from core.enrichment.appetite_rows import attach_appetite
from core.enrichment.note_scope import row_note_scope
from core.models.appetite import AppetiteDraft, Cell, Scope
from core.models.ingest import IncomingChunk
from core.resolution.authority import resolve_fact
from tests.unit.resolution_builders import KEY, st
from tests.unit.test_appetite_rows import cell, chunk

pytestmark = pytest.mark.unit
NOTE = "note-x applies to this class."
PRINTED = {"GL": "General Liability"}  # the printed header of a code the wording table knows


def row(note: str | None, *columns: str, label: str = "class-a") -> IncomingChunk:
    cells = [
        replace(cell("Preferred", PRINTED.get(col, col), label), row_note=note) for col in columns
    ]
    return chunk(cells)


def drafts(chunks: list[IncomingChunk]) -> dict[tuple[str, str], AppetiteDraft]:
    out, _ = attach_appetite(chunks, "Carrier-X")
    return {(d.class_label, d.lob_code): d for c in out for d in c.appetite}


def kinds(d: AppetiteDraft) -> list[tuple[str, str]]:
    return [(c.kind, c.text) for c in row_conditions(d, Scope(None, "unknown", "unknown"))]


def test_a_matrix_row_note_becomes_a_row_note_condition_on_every_line_of_that_row() -> None:
    got = drafts([row(NOTE, "BOP", "GL"), row(None, "BOP", "GL", label="class-b")])
    for lob in ("BOP", "GL"):
        assert kinds(got[("class-a", lob)]) == [("row_note", NOTE)]
        assert got[("class-a", lob)].footnote is None  # a row note is not the star footnote
        assert kinds(got[("class-b", lob)]) == []


def test_a_note_naming_one_line_attaches_only_to_that_lines_row() -> None:
    got = drafts([row("Only general liability is affected.", "BOP", "General Liability")])
    assert kinds(got[("class-a", "GL")]) == [("row_note", "Only general liability is affected.")]
    assert kinds(got[("class-a", "BOP")]) == []


def test_a_note_naming_a_column_by_its_code_attaches_only_to_that_column() -> None:
    note = "WC not eligible: XX, YY"
    got = drafts([row(note, "BOP", "Workers' Comp", "GL")])
    assert kinds(got[("class-a", "WC")]) == [("row_note", note)]
    assert kinds(got[("class-a", "BOP")]) == [] and kinds(got[("class-a", "GL")]) == []


def test_a_note_naming_several_of_this_rows_lines_attaches_to_all_with_the_several_lines_kind() -> (
    None
):
    note = "BOP and WC are not eligible."
    got = drafts([row(note, "BOP", "WC", "GL")])
    for lob in ("BOP", "WC", "GL"):
        assert kinds(got[("class-a", lob)]) == [("row_note_several_lines", note)]


def test_a_row_note_naming_a_line_outside_this_row_is_unresolved_never_a_condition() -> None:
    note = "Monoline GL coverage is available elsewhere."
    d = drafts([row(note, "BOP", "WC")])[("class-a", "BOP")]
    assert kinds(d) == []
    assert [(u.kind, u.text, u.target_lob) for u in d.unresolved] == [
        ("note_names_another_line", note, "GL")
    ]


def test_a_row_with_no_note_has_no_row_note_condition() -> None:
    d = drafts([row(None, "BOP", "WC")])[("class-a", "BOP")]
    assert kinds(d) == [] and d.unresolved == () and d.disclaimers == ()


def test_a_row_note_never_changes_the_verdict() -> None:
    with_note = drafts([row(NOTE, "GL")])[("class-a", "GL")]
    without = drafts([row(None, "GL")])[("class-a", "GL")]
    sc = Scope("US-TX", "explicit_inclusion", "expanded")

    def verdict(d: AppetiteDraft) -> object:
        conds = tuple(replace(c, target_lob=None) for c in row_conditions(d, sc))
        v = resolve_fact(KEY, [st("s1", "target", conditions=conds)])
        return replace(
            v, conditions=(), winner=replace(v.winner, conditions=())
        )  # only the shown conditions may differ

    assert kinds(with_note) and not kinds(without)
    assert verdict(with_note) == verdict(without)
    assert resolve_fact(KEY, [st("s1", "target")]).state == "decided"


def test_a_row_note_on_every_row_of_a_document_is_a_disclaimer() -> None:
    got = drafts([row(NOTE, "BOP", "GL"), row(NOTE, "BOP", "GL", label="class-b")])
    for d in got.values():
        assert kinds(d) == [] and d.disclaimers == (NOTE,)


def test_a_star_note_and_a_row_note_on_one_row_are_both_kept() -> None:
    star = "*Subject to state guidelines."
    base = chunk([replace(cell("Preferred", "BOP", "class-a*"), row_note=NOTE)])
    page = replace(chunk([cell("Preferred")]), chunk_kind="prose", cells=(), text=star)
    other = row(None, "BOP", label="class-b")
    d = drafts([base, page, other])[("class-a", "BOP")]
    assert d.footnote == star and kinds(d) == [("row_note", NOTE)]


def test_the_scope_function_reports_its_outcome() -> None:
    cols = [("BOP", ("BOP",)), ("Workers' Comp", ("WC",))]
    assert row_note_scope("WC", "WC not eligible", cols).outcome == "column"
    assert row_note_scope("BOP", "BOP and WC", cols).outcome == "several"
    assert row_note_scope("BOP", "Quote GL elsewhere", cols).outcome == "another_line"
    assert row_note_scope("BOP", NOTE, cols).outcome == "all_lines"
    assert row_note_scope("BOP", "", cols).outcome == "no_note"
    assert Cell("r", "c", "m", "t", 1).row_note is None


def test_a_note_scoped_to_one_line_leaves_a_mark_on_the_other_lines_never_silently_dropped() -> (
    None
):
    """Owner ruling 2026-12-12: removing a note from a row is worse than adding one, so the rows step 1
    leaves out carry an unresolved `note_scoped_to_other_line` (shown and counted, never a condition)."""
    note = "WC not eligible: XX, YY"
    got = drafts([row(note, "BOP", "Workers' Comp", "GL")])
    assert [c.kind for c in got[("class-a", "WC")].unresolved] == []
    for lob in ("BOP", "GL"):
        d = got[("class-a", lob)]
        assert kinds(d) == []  # still not a condition
        assert [(c.kind, c.text, c.target_lob) for c in d.unresolved] == [
            ("note_scoped_to_other_line", note, "WC")
        ]
    assert (
        row_note_scope("GL", note, [("Workers' Comp", ("WC",)), ("GL", ("GL",))]).outcome
        == "column"
    )


@pytest.mark.parametrize("mark", ["+", "*", " † "])
def test_a_row_note_that_is_only_a_marker_is_never_a_condition_but_an_unresolved_marker(
    mark: str,
) -> None:
    """A marker points at text printed elsewhere; alone it says nothing to a producer (owner ruling
    2026-12-12). It is shown and counted as unresolved, never a condition, never dropped."""
    got = drafts([row(mark, "BOP", "GL"), row(None, "BOP", "GL", label="class-b")])
    for lob in ("BOP", "GL"):
        d = got[("class-a", lob)]
        assert d.row_note is None
        assert [(u.kind, u.text) for u in d.unresolved] == [("marker_without_meaning", mark)]
        assert d.appetite == got[("class-b", lob)].appetite
    assert row_note_scope("BOP", mark, [("BOP", ("BOP",))]).outcome == "marker"


def test_a_row_note_acronym_that_is_a_columns_initials_but_not_matched_is_marked_never_scoped() -> (
    None
):
    """Measurement (b), owner ruling 2026-12-12: counted, never scope."""
    got = drafts([row("PL referrals only.", "BOP", "Professional Liability- E/O")])
    plain = drafts([row(None, "BOP", "Professional Liability- E/O")])
    for lob in ("BOP", "EO"):
        d = got[("class-a", lob)]
        assert kinds(d) == [("row_note", "PL referrals only.")]  # step 3, exactly as before
        assert [(u.kind, u.text) for u in d.unresolved] == [
            ("row_note_unmatched_acronym", "PL referrals only.")
        ]
        assert d.unresolved[0].target_lob == "PL"
        assert d.appetite == plain[("class-a", lob)].appetite


def test_a_state_code_is_never_an_unmatched_acronym() -> None:
    d = drafts([row("Not available in CA.", "BOP", "Commercial Auto")])[("class-a", "BOP")]
    assert [u.kind for u in d.unresolved] == []


def test_a_note_that_names_its_column_directly_carries_no_unmatched_acronym_mark() -> None:
    got = drafts([row("GL only", "BOP", "GL")])
    assert [u.kind for d in got.values() for u in d.unresolved if "acronym" in u.kind] == []
