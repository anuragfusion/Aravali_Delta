"""Disclaimers and unresolved notes on a verdict (ADR 0046): their own fields, never mixed into
conditions, shown once, and a row's own read exclusion decides its state. Pure; fictitious ids."""

from core.models.appetite import Condition
from core.resolution.authority import resolve_fact
from tests.unit.resolution_builders import KEY, st

DISCLAIMER = Condition("document_disclaimer", "Varies by state")
OTHER_LINE = Condition("note_names_another_line", "*Quote monoline GL.", "GL")


def test_a_disclaimer_is_its_own_field_and_never_a_condition() -> None:
    v = resolve_fact(KEY, [st("s1", "acceptable", disclaimers=(DISCLAIMER,))])
    assert [(c.kind, c.text) for c in v.disclaimers] == [("document_disclaimer", DISCLAIMER.text)]
    assert v.conditions == ()


def test_a_disclaimer_is_shown_once_with_every_statement_that_carries_it() -> None:
    v = resolve_fact(
        KEY,
        [st("s1", "acceptable", disclaimers=(DISCLAIMER,)),
         st("s2", "acceptable", disclaimers=(DISCLAIMER,))],
    )  # fmt: skip
    assert [(c.text, c.statement_ids) for c in v.disclaimers] == [(DISCLAIMER.text, ("s1", "s2"))]


def test_ambiguous_is_shown_never_dropped_and_never_a_condition() -> None:
    v = resolve_fact(KEY, [st("s1", "acceptable", unresolved=(OTHER_LINE,))])
    assert [(c.kind, c.target_lob) for c in v.unresolved_notes] == [
        ("note_names_another_line", "GL")
    ]
    assert v.conditions == () and v.state == "decided"


def test_a_row_with_a_read_exclusion_says_not_written_in_the_state_it_names() -> None:
    """Row 14: "BOP not available in TX" was read, kept on the chunk, and lost before the row. The row
    now carries it, and the state it names is `not_written`, with the row cited."""
    row = st("bop", "acceptable", coverage="unresolved", jurisdiction=None, excluded=("US-TX",))
    assert resolve_fact(KEY, [row]).state == "not_written"
