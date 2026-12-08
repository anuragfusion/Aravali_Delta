"""Conditions written onto appetite rows (ADR 0043): a restriction printed in a class label travels on
every line's row, the core name is the class a producer asks for, the printed label is kept, and a
title covering part of a state marks every row partial. Cells are in-memory and fictitious."""

from dataclasses import replace

import pytest

from core.enrichment.appetite_rows import map_cells, scopes
from core.models.appetite import Cell, Condition
from core.models.ingest import IncomingChunk
from tests.unit.test_appetite_rows import chunk

pytestmark = pytest.mark.unit
PRINTED = "Class-1 (Excl General Liability)"


def restricted(column: str) -> Cell:
    return Cell(
        "Class-1", column, "Preferred", f"{PRINTED} - {column}: Preferred.", 1,
        restriction="Excl General Liability", printed_label=PRINTED,
    )  # fmt: skip


def test_a_restriction_in_a_class_label_is_carried_on_every_line() -> None:
    """Printed on the class, not on a line: which lines it touches is not the document's statement
    (owner ruling 2026-12-08; docs/verify.md asks whether it is BOP only)."""
    drafts, _ = map_cells(
        chunk([restricted("BOP"), restricted("Workers' Compensation")]), "AmTrust"
    )
    assert len(drafts) == 2
    assert {d.restriction for d in drafts} == {"Excl General Liability"}


def test_the_class_is_its_core_name_and_the_printed_label_is_kept() -> None:
    (d,) = map_cells(chunk([restricted("BOP")]), "AmTrust")[0]
    assert (d.class_label, d.printed_label) == ("Class-1", PRINTED)


def test_a_row_without_a_restriction_has_none() -> None:
    (d,) = map_cells(
        chunk([Cell("Class-1", "BOP", "Preferred", "Class-1 - BOP: Preferred.", 1)]), "AmTrust"
    )[0]
    assert d.restriction is None and d.printed_label is None


def _scoped(prov: dict[str, object]) -> IncomingChunk:
    return replace(
        chunk([]), jurisdiction_mode="explicit_inclusion", jurisdictions=("US-NY",),
        provenance={"scope_resolution": {"value": "expanded"}} | prov,
    )  # fmt: skip


def test_a_partial_title_marks_every_row_partial_in_its_own_words() -> None:
    words = "New York State (excludes NYC)"
    (sc,) = scopes(_scoped({"jurisdiction_partial": {"value": words}}))
    assert (sc.code, sc.partial) == ("US-NY", words)


def test_a_whole_state_scope_is_not_partial() -> None:
    (sc,) = scopes(_scoped({}))
    assert sc.partial is None


def test_conditions_written_for_a_row() -> None:
    from core.db.repositories.appetite import row_conditions

    (d,) = map_cells(chunk([restricted("BOP")]), "AmTrust")[0]
    (sc,) = scopes(_scoped({"jurisdiction_partial": {"value": "New York City"}}))
    assert row_conditions(d, sc) == [
        Condition("restriction", "Excl General Liability"),
        Condition("partial_jurisdiction", "New York City"),
    ]
