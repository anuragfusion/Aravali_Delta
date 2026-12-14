"""Cells to appetite rows (ADR 0027): the carrier's own word is kept, an unmapped word is `unknown`,
and nothing is guessed. Cells here are in-memory and obviously fictitious ("Carrier-X", "Class-1")."""

import pytest

from core.enrichment.appetite_rows import attach_appetite, level_for, map_cells
from core.enrichment.note_scope import StarLine
from core.models.appetite import Cell
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit


def cell(
    meaning: str, column: str = "BOP", row: str = "Class-1", mods: tuple[str, ...] = ()
) -> Cell:
    return Cell(row, column, meaning, f"{row} - {column}: {meaning}.", 1, mods)


def chunk(cells: list[Cell], notes: str = "") -> IncomingChunk:
    text = "\n".join([c.text for c in cells] + ([f"Table note: {notes}"] if notes else []))
    return IncomingChunk(
        chunk_hash="h", slot_key="s", stable_path="p", display_path="d", ordinal=0, text=text,
        token_count=5, chunk_kind="table_row", authority_type="carrier_published",
        cells=tuple(cells),
    )  # fmt: skip


def test_a_known_word_maps_to_its_level_and_keeps_the_carriers_own_label() -> None:
    drafts, skipped = map_cells(chunk([cell("Preferred")]), "AmTrust")
    (d,) = drafts
    assert (d.lob_code, d.class_label, d.appetite, d.raw_label) == (
        "BOP",
        "Class-1",
        "target",
        "Preferred",
    )
    assert d.evidence == "Class-1 - BOP: Preferred." and d.page == 1 and skipped == ()


def test_the_four_words_of_chubbs_one_line_legend_map_as_the_owner_ruled() -> None:
    """Chubb Small Business Appetite Guide, December 2023 (owner ruling 2026-12-14, ADR 0061; the
    readings mirror AmTrust's in ADR 0027)."""
    want = {
        "Preferred": ("target", 0.9),
        "Eligible": ("acceptable", 0.7),
        "Limited Eligibility": ("restricted", 0.7),
        "Ineligible": ("declined", 0.9),
    }
    for word, (level, confidence) in want.items():
        assert level_for(word, "Chubb") == (level, confidence)
        (d,), _ = map_cells(chunk([cell(word, "Crime")]), "Chubb")
        assert (d.appetite, d.raw_label) == (level, word)


def test_chubbs_bop_column_is_the_bop_line() -> None:
    """Owner ruling 2026-12-14 (ADR 0061): "Chubb BOP" is the business owner's policy."""
    (d,), skipped = map_cells(chunk([cell("Ineligible", "Chubb BOP")]), "Chubb")
    assert (d.lob_code, d.appetite) == ("BOP", "declined") and skipped == ()


def test_chubbs_management_liability_columns_are_their_lines() -> None:
    """Owner ruling 2026-12-14 (ADR 0061): Fiduciary, EPL and D&O are those lines."""
    for column, lob in (("Fiduciary", "FIDUCIARY"), ("EPL", "EPLI"), ("D&O", "DO")):
        (d,), _ = map_cells(chunk([cell("Preferred", column)]), "Chubb")
        assert (d.lob_code, d.appetite) == (lob, "target")


def test_chubbs_product_columns_name_no_line_and_make_no_row() -> None:
    """Owner ruling 2026-12-14 (ADR 0061): a bundled product's "Ineligible" is about the product's fit
    (DigiTech for technology firms, ProERM for professional services), CyberERM's would read as a cyber
    decline for technology classes DigiTech writes, and BOA is not a commercial line: none is mapped."""
    for column in ("CyberERM", "DigiTech", "ProERM", "Business Owner Accident (BOA)"):
        drafts, skipped = map_cells(chunk([cell("Ineligible", column)]), "Chubb")
        assert drafts == () and skipped, column


def test_a_word_the_table_does_not_know_is_unknown_never_a_guess() -> None:
    (d,), _ = map_cells(chunk([cell("Sometimes, maybe")]), "AmTrust")
    assert d.appetite == "unknown" and d.raw_label == "Sometimes, maybe"


def test_a_carrier_with_no_wording_table_gets_unknown_rows_not_none() -> None:
    (d,), _ = map_cells(chunk([cell("Preferred")]), "Carrier-X")
    assert d.appetite == "unknown" and d.raw_label == "Preferred"
    (d,), _ = map_cells(chunk([cell("Preferred")]), None)
    assert d.appetite == "unknown"


def test_a_cell_marked_twice_is_unknown_because_the_guide_resolves_neither() -> None:
    both = (
        "Both marks are shown: Potential P&C program capability; Actively written - within appetite"
    )
    (d,), _ = map_cells(chunk([cell(both, "WORKERS' COMP")]), "CNA")
    assert d.appetite == "unknown" and d.lob_code == "WC"


def test_a_combined_column_makes_one_row_per_line_with_the_same_appetite() -> None:
    drafts, _ = map_cells(chunk([cell("Limited or No App", "Chubb BOP & GL")]), "Chubb")
    assert sorted((d.lob_code, d.appetite) for d in drafts) == [
        ("BOP", "restricted"),
        ("GL", "restricted"),
    ]


def test_a_column_that_names_no_known_line_makes_no_row_and_is_reported() -> None:
    drafts, skipped = map_cells(chunk([cell("Preferred", "Mystery Cover")]), "AmTrust")
    assert drafts == () and skipped == ("Mystery Cover",)


def test_the_plus_on_a_cyber_cell_adds_an_eo_row_and_no_plus_adds_none() -> None:
    col = 'Cyber; E&O indicated with "+"'
    with_plus, _ = map_cells(
        chunk([cell("Strong Appetite", col, mods=("Indicates E&O",))]), "Chubb"
    )
    without, _ = map_cells(chunk([cell("Strong Appetite", col)]), "Chubb")
    assert sorted(d.lob_code for d in with_plus) == ["CYBER", "EO"]
    assert [d.lob_code for d in without] == ["CYBER"]


def test_a_starred_row_loses_the_star_keeps_the_note_and_loses_confidence() -> None:
    """The note is the page's own "*" line (ADR 0046, 2026-12-09): the table's notes are no longer
    what a star points at, so a star with no star line is carried as an unresolved note."""
    plain, _ = map_cells(chunk([cell("Preferred", row="Class-2")]), "AmTrust")
    line = StarLine("*Subject to state guidelines.")
    starred, _ = map_cells(chunk([cell("Preferred", row="Class-2*")]), "AmTrust", [line])
    assert starred[0].class_label == "Class-2" and starred[0].appetite == "target"
    assert starred[0].footnote == "*Subject to state guidelines."
    assert starred[0].confidence < plain[0].confidence


def test_a_cell_whose_sentence_is_not_in_the_chunk_is_dropped_and_reported() -> None:
    c = chunk([cell("Preferred")])
    forged = Cell("Class-1", "BOP", "Preferred", "text that is not in the chunk", 1)
    drafts, skipped = map_cells(IncomingChunk(**{**c.__dict__, "cells": (forged,)}), "AmTrust")
    assert drafts == () and skipped == ("evidence not in chunk: BOP",)


def test_attach_sets_the_drafts_on_table_row_chunks_only() -> None:
    row = chunk([cell("Preferred")])
    prose = IncomingChunk(**{**row.__dict__, "chunk_kind": "prose", "cells": ()})
    out, skipped = attach_appetite([row, prose], "AmTrust")
    assert len(out[0].appetite) == 1 and out[1].appetite == () and skipped == ()
