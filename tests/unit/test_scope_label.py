"""ADR 0055 (accepted 2026-12-14): how each returned chunk meets the asked states. Only what the text
states (owner's rule 1); a state outside a chunk's exclusion list is "not in the exclusion list", never
included (rule 2); nothing is inferred between states (rule 5). Pure."""

import pytest

from core.retrieval.scope_label import jurisdiction_match

pytestmark = pytest.mark.unit
TX = ("US-TX",)


@pytest.mark.parametrize(
    ("mode", "juris", "excl", "asked", "label"),
    [
        ("explicit_inclusion", ("US-TX", "US-OK"), (), TX, "stated"),
        ("unknown", (), ("US-AZ", "US-TX"), TX, "excluded"),
        ("unknown", (), ("US-CA",), TX, "not_in_exclusion_list"),
        ("unknown", (), (), TX, "unstated"),
        ("varies_unspecified", (), (), TX, "unstated"),
        ("explicit_exclusion", ("US-OK",), ("US-TX",), TX, "excluded"),  # all states except TX
        ("explicit_inclusion", ("US-TX",), (), (), None),  # no state asked: nothing to meet
        ("explicit_inclusion", ("US-CA",), (), ("US-TX", "US-CA"), "stated"),  # any asked state
    ],
)
def test_jurisdiction_match(
    mode: str,
    juris: tuple[str, ...],
    excl: tuple[str, ...],
    asked: tuple[str, ...],
    label: str | None,
) -> None:
    assert jurisdiction_match(mode, juris, excl, asked) == label


def test_a_blind_mode_never_reads_as_stated_even_with_a_stray_array() -> None:
    # invariant 2: unknown is never all, whatever its array holds
    assert jurisdiction_match("unknown", ("US-TX",), (), TX) == "unstated"


def test_stated_wins_over_an_exclusion_of_another_asked_state() -> None:
    assert (
        jurisdiction_match("explicit_inclusion", ("US-TX",), ("US-CA",), ("US-TX", "US-CA"))
        == "stated"
    )
