"""A starred cell and the page's "*" line (ADR 0046): the note reaches only the rows it is about; what
cannot be resolved is carried as an unresolved note, never joined to the wrong row and never dropped;
a read exclusion reaches the row (it was read, then lost between the chunk and the row). In-memory,
fictitious cells ("Class-1") and text; no carrier is named."""

from dataclasses import replace

import pytest

from core.enrichment.appetite_rows import attach_appetite, draft_scopes, scopes
from core.models.appetite import Cell
from core.models.ingest import IncomingChunk
from tests.unit.test_appetite_rows import cell, chunk

pytestmark = pytest.mark.unit
BOP_LINE = "*BOP not available in: AK, TX."


def page(line: str, excluded: tuple[str, ...] = ()) -> IncomingChunk:
    """The page's own "*" line: a chunk of its own, as a footer is."""
    base = chunk([cell("Preferred")])
    span = {"jurisdiction_mode": {"value": "unknown", "evidence_span": line.rstrip(".")}}
    return replace(base, chunk_kind="prose", cells=(), text=f"Some page text.\n{line}",
                   jurisdiction_exclusions=excluded, provenance=span)  # fmt: skip


def row(*columns: str, label: str = "Class-1*") -> IncomingChunk:
    return chunk([cell("Preferred", col, label) for col in columns])


def drafts(chunks: list[IncomingChunk]) -> dict[str, object]:
    out, _ = attach_appetite(chunks, "Carrier-X")
    return {d.lob_code: d for c in out for d in c.appetite}


def test_a_note_naming_this_line_is_its_condition_and_a_note_naming_another_is_not() -> None:
    got = drafts([row("BOP", "WC"), page(BOP_LINE, ("US-AK", "US-TX"))])
    assert got["BOP"].footnote == BOP_LINE and got["BOP"].unresolved == ()
    assert got["WC"].footnote is None and got["WC"].unresolved == ()  # BOP's row carries it


def test_a_note_about_a_line_with_no_row_is_pending_and_not_a_condition_on_the_rows() -> None:
    got = drafts([row("BOP"), page("*Agents can also quote monoline GL for these classes.")])
    d = got["BOP"]
    assert d.footnote is None
    assert [(u.kind, u.target_lob) for u in d.unresolved] == [("note_names_another_line", "GL")]


def test_a_star_with_no_star_line_is_ambiguous_never_the_table_notes() -> None:
    """The table's own notes (a glossary, a program note) are not what a star points at."""
    c = chunk([cell("Preferred", "BOP", "Class-1*")], notes="BOP: Businessowners Policy - WC: x")
    (d,) = attach_appetite([c], "Carrier-X")[0][0].appetite
    assert d.footnote is None and [u.kind for u in d.unresolved] == ["star_without_note"]


def test_a_starred_cell_still_loses_confidence() -> None:
    plain = drafts([row("BOP", label="Class-1")])["BOP"]
    starred = drafts([row("BOP"), page("*Subject to state guidelines.")])["BOP"]
    assert starred.confidence < plain.confidence


def test_an_unstarred_row_gets_no_note_at_all() -> None:
    got = drafts([row("BOP", label="Class-1"), page(BOP_LINE, ("US-TX",))])["BOP"]
    assert got.footnote is None and got.unresolved == () and got.excluded == ()


def test_a_read_exclusion_reaches_the_row_it_is_about() -> None:
    """Read from the line, stored on the chunk, then lost: "BOP not available in TX" never reached the
    BOP row. It does now, and only that row."""
    got = drafts([row("BOP", "WC"), page(BOP_LINE, ("US-AK", "US-TX"))])
    assert got["BOP"].excluded == ("US-AK", "US-TX") and got["WC"].excluded == ()


def test_an_exclusion_read_from_another_sentence_is_not_this_lines() -> None:
    """The chunk's exclusions count only when the chunk's evidence IS the star line."""
    other = replace(page(BOP_LINE, ("US-TX",)), provenance={})
    assert drafts([row("BOP"), other])["BOP"].excluded == ()


def test_a_row_with_read_exclusions_and_no_stated_states_says_where_it_does_not_apply() -> None:
    c = row("BOP")
    (d,) = attach_appetite([c, page(BOP_LINE, ("US-TX",))], "Carrier-X")[0][0].appetite
    (sc,), why = draft_scopes(
        attach_appetite([c, page(BOP_LINE, ("US-TX",))], "Carrier-X")[0][0], d
    )
    assert (sc.code, sc.mode, sc.resolution, sc.excluded) == (
        None, "explicit_exclusion", "blocked_on_reference", ("US-TX",),
    )  # fmt: skip
    assert why is None


def test_an_exclusion_never_overrides_the_states_a_chunk_states() -> None:
    """Two statements of where: never merged by guessing. The stated states stay, and the exclusion
    is carried as an unresolved note."""
    c = replace(row("BOP"), jurisdiction_mode="explicit_inclusion", jurisdictions=("US-CA",),
                provenance={"scope_resolution": {"value": "expanded"}})  # fmt: skip
    (d,) = attach_appetite([c, page(BOP_LINE, ("US-TX",))], "Carrier-X")[0][0].appetite
    got, why = draft_scopes(replace(c, appetite=(d,)), d)
    assert got == scopes(c) and why is not None and why.kind == "exclusion_not_applied"


def test_several_star_lines_on_a_page_are_never_joined() -> None:
    both = [page(BOP_LINE), page("*Subject to state guidelines.")]
    got = drafts([row("BOP"), *both])["BOP"]
    assert got.footnote is None and [u.kind for u in got.unresolved] == ["several_star_notes"]


def test_a_footer_on_every_row_of_a_document_is_a_disclaimer_and_not_a_row_condition() -> None:
    cells = [replace(cell("Preferred", "BOP", f"Class-{i}"), condition="Varies by state")
             for i in (1, 2)]  # fmt: skip
    got, _ = attach_appetite([chunk([c]) for c in cells], "Carrier-X")
    ds = [d for c in got for d in c.appetite]
    assert all(d.footnote is None and d.disclaimers == ("Varies by state",) for d in ds)


def test_a_footer_on_some_rows_stays_a_condition() -> None:
    a = replace(cell("Preferred", "BOP", "Class-1"), condition="Varies by state")
    b: Cell = cell("Preferred", "BOP", "Class-2")
    got, _ = attach_appetite([chunk([a]), chunk([b])], "Carrier-X")
    ds = {d.class_label: d for c in got for d in c.appetite}
    assert ds["Class-1"].footnote == "Varies by state" and ds["Class-1"].disclaimers == ()
