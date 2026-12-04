"""Which states a row carries, from its chunk's mode (ADR 0028 decision 5). Only a stated or an
already-expanded list becomes states; everything else is one row with no state (invariant 2).
Fictitious state lists: these test shape, not coverage."""

import pytest

from core.enrichment.appetite_rows import scopes
from core.models.appetite import Scope
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit


def chunk(
    mode: str | None,
    states: tuple[str, ...] = (),
    resolution: str | None = None,
    excluded: tuple[str, ...] = (),
) -> IncomingChunk:
    prov = {"scope_resolution": {"value": resolution}} if resolution else {}
    return IncomingChunk(
        chunk_hash="h", slot_key="s", stable_path="p", display_path="d", ordinal=0, text="t",
        token_count=1, chunk_kind="table_row", authority_type="carrier_published",
        jurisdiction_mode=mode, jurisdictions=states, jurisdiction_exclusions=excluded,
        provenance=prov,
    )  # fmt: skip


def test_a_stated_list_is_one_row_per_state() -> None:
    got = scopes(chunk("explicit_inclusion", ("US-CA", "US-TX"), "expanded"))
    assert got == (
        Scope("US-CA", "explicit_inclusion", "expanded", ()),
        Scope("US-TX", "explicit_inclusion", "expanded", ()),
    )


@pytest.mark.parametrize("mode", ["all_except", "explicit_exclusion"])
def test_an_expanded_exclusion_is_one_row_per_state_left_and_keeps_what_was_excluded(
    mode: str,
) -> None:
    got = scopes(chunk(mode, ("US-CA", "US-TX"), "expanded", ("US-HI",)))
    assert got == (
        Scope("US-CA", mode, "expanded", ("US-HI",)),
        Scope("US-TX", mode, "expanded", ("US-HI",)),
    )


@pytest.mark.parametrize("mode", ["all_except", "explicit_exclusion"])
def test_an_exclusion_that_could_not_be_expanded_is_one_row_with_no_state_and_its_exclusions(
    mode: str,
) -> None:
    """The reference value is unverified: never fill in "all states". The exclusions stay so a later
    verified value can re-expand it."""
    assert scopes(chunk(mode, (), "blocked_on_reference", ("US-HI",))) == (
        Scope(None, mode, "blocked_on_reference", ("US-HI",)),
    )


def test_an_exclusion_with_no_resolution_is_never_expanded() -> None:
    """Neither expanded nor blocked: nothing says it can be filled, so it is an unknown scope."""
    assert scopes(chunk("all_except", (), None, ("US-HI",))) == (
        Scope(None, "unknown", "unknown", ("US-HI",)),
    )


def test_an_exclusion_that_says_expanded_but_has_no_states_is_not_trusted() -> None:
    assert scopes(chunk("all_except", (), "expanded", ("US-HI",))) == (
        Scope(None, "unknown", "unknown", ("US-HI",)),
    )


def test_varies_by_state_is_one_row_with_no_state_and_never_expanded() -> None:
    assert scopes(chunk("varies_unspecified", (), "unknown")) == (
        Scope(None, "varies_unspecified", "unknown", ()),
    )


@pytest.mark.parametrize("mode", [None, "unknown", "explicit_inclusion"])
def test_no_stated_state_is_an_unknown_scope(mode: str | None) -> None:
    """An explicit mode with an empty list, or no mode, is unknown: the state is never invented."""
    assert scopes(chunk(mode)) == (Scope(None, "unknown", "unknown", ()),)
