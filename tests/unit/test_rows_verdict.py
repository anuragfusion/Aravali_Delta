"""The three bands (owner ruling 2026-12-09): a first ingest with 0 rows is flagged (`no_rows`), rows
fallen under the ratio are flagged (`rows_dropped`), rows gone from a document that had them HALT
(`rows_vanished`): a guide with no class in it is not a guide, it is the reader breaking."""

import pytest

from core.hashing.rows_fell import HALT_VERDICTS, rows_verdict

pytestmark = pytest.mark.unit
RATIO = 0.5


def test_a_first_ingest_with_zero_rows_is_flagged_no_rows() -> None:
    assert rows_verdict(None, 0, RATIO) == "no_rows"


def test_a_first_ingest_with_rows_is_ok() -> None:
    assert rows_verdict(None, 10, RATIO) == "ok"


def test_rows_that_were_zero_and_stay_zero_are_still_no_rows_not_a_halt() -> None:
    assert rows_verdict(0, 0, RATIO) == "no_rows"
    assert "no_rows" not in HALT_VERDICTS


def test_non_zero_to_zero_is_rows_vanished_and_halts() -> None:
    assert rows_verdict(40, 0, RATIO) == "rows_vanished"
    assert rows_verdict(1, 0, RATIO) == "rows_vanished"
    assert "rows_vanished" in HALT_VERDICTS


def test_rows_under_the_ratio_are_dropped_and_do_not_halt() -> None:
    assert rows_verdict(100, 49, RATIO) == "rows_dropped"
    assert "rows_dropped" not in HALT_VERDICTS


def test_rows_at_or_above_the_ratio_are_ok() -> None:
    assert rows_verdict(100, 50, RATIO) == "ok"
    assert rows_verdict(100, 100, RATIO) == "ok"
    assert rows_verdict(100, 300, RATIO) == "ok"


def test_zero_to_some_is_ok() -> None:
    assert rows_verdict(0, 5, RATIO) == "ok"
