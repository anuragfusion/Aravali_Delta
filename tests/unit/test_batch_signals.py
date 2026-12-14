"""After every ingest batch the signals are PRINTED (owner ruling 2026-12-09): the ops view is where
flags live and nobody reads it (26 runs sat three days). A zero is printed too: a line that only
appears when it is wrong cannot be told from a script that did not run."""

import pytest

from ops.batch_signals import SIGNALS, format_signals

pytestmark = pytest.mark.unit
ZERO = dict.fromkeys(SIGNALS, 0)


def test_the_signals_are_the_ones_the_owner_named() -> None:
    assert SIGNALS == (
        "no_rows", "rows_dropped", "shapes_none", "shapes_unrecorded", "quarantined", "retry_orphans",
        "prose_declared", "parked_chunks", "row_note_unmatched_acronym", "reader_pages_unread",
        "reader_rows", "reader_rows_no_code", "reader_grid_unknown", "reader_grid_unmeasurable",
        "reader_grid_near_miss", "reader_grid_key_incomplete", "reader_empty_with_pattern_rows",
    )  # fmt: skip


def test_every_signal_is_printed_even_at_zero() -> None:
    out = "\n".join(format_signals(ZERO))
    assert all(name in out for name in SIGNALS)


def test_a_signal_above_zero_is_marked_and_a_zero_is_not() -> None:
    lines = format_signals(ZERO | {"no_rows": 3})
    (hit,) = [x for x in lines if "no_rows" in x]
    (quiet,) = [x for x in lines if "rows_dropped" in x]
    assert hit.startswith("!") and not quiet.startswith("!")


def test_a_missing_signal_is_an_error_not_a_zero() -> None:
    """NULL is never read as zero (invariant 17): a count that was not computed must not look clean."""
    with pytest.raises(KeyError):
        format_signals({k: 0 for k in SIGNALS if k != "rows_dropped"})


def test_prose_declared_is_marked_when_it_rises_above_zero() -> None:
    """The escape hatch is counted: every one declared is on the screen."""
    assert any(
        x.startswith("!") for x in format_signals(ZERO | {"prose_declared": 1}) if "prose" in x
    )
