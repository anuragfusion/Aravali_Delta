"""Conditions written onto appetite rows (ADR 0043): a title covering part of a state marks every row
partial, and a row's restriction and partial scope are written as its conditions. In-memory and
fictitious. (The three tests of how the pattern path cut a restriction out of a printed class label
retired with it, ADR 0056.)"""

from dataclasses import replace

import pytest

from core.enrichment.jurisdictions import scopes
from core.models.appetite import AppetiteDraft, Condition
from core.models.ingest import IncomingChunk
from tests.unit.test_appetite_scopes import chunk

pytestmark = pytest.mark.unit


def _scoped(prov: dict[str, object]) -> IncomingChunk:
    base = chunk("explicit_inclusion", ("US-NY",), "expanded")
    return replace(base, provenance=base.provenance | prov)


def test_a_partial_title_marks_every_row_partial_in_its_own_words() -> None:
    words = "New York State (excludes NYC)"
    (sc,) = scopes(_scoped({"jurisdiction_partial": {"value": words}}))
    assert (sc.code, sc.partial) == ("US-NY", words)


def test_a_whole_state_scope_is_not_partial() -> None:
    (sc,) = scopes(_scoped({}))
    assert sc.partial is None


def test_conditions_written_for_a_row() -> None:
    from core.db.repositories.appetite import row_conditions

    d = AppetiteDraft("BOP", "Class-1", "target", "Meaning one", 0.9, "e", 1,
                      restriction="Excl General Liability")  # fmt: skip
    (sc,) = scopes(_scoped({"jurisdiction_partial": {"value": "New York City"}}))
    assert row_conditions(d, sc) == [
        Condition("restriction", "Excl General Liability"),
        Condition("partial_jurisdiction", "New York City"),
    ]
