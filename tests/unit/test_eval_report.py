"""The per-carrier report (ops/eval_report.py): a change's effect carrier by carrier and split by split,
so a gain concentrated in one carrier, or a carrier that breaks, is seen. Neutral words."""

import pytest

from ops.eval_report import compare, per_carrier

pytestmark = pytest.mark.unit
SPLITS = {"development": ["Carrier A", "Carrier B"], "sealed": ["Carrier C"]}


def row(carrier: str, rank: int | None, mode: str = "carrier") -> dict[str, object]:
    return {"carrier": carrier, "mode": mode, "rank_intact": rank, "visual": False}


def test_recall_is_reported_per_carrier_and_split() -> None:
    rows = [row("Carrier A", 1), row("Carrier A", 9), row("Carrier B", None), row("Carrier C", 2)]
    got = per_carrier(rows, SPLITS, at=5)
    assert got[("development", "Carrier A", "carrier")] == {"n": 2, "recall": 0.5}
    assert got[("development", "Carrier B", "carrier")] == {"n": 1, "recall": 0.0}
    assert got[("sealed", "Carrier C", "carrier")] == {"n": 1, "recall": 1.0}


def test_questions_about_a_mark_are_left_out_as_in_the_summary() -> None:
    rows = [row("Carrier A", 1), {**row("Carrier A", None), "visual": True}]
    assert per_carrier(rows, SPLITS, at=5)[("development", "Carrier A", "carrier")]["n"] == 1


def test_a_comparison_flags_every_carrier_that_fell() -> None:
    before = per_carrier([row("Carrier A", 1), row("Carrier B", 1)], SPLITS, at=5)
    after = per_carrier([row("Carrier A", 1), row("Carrier B", None)], SPLITS, at=5)
    lines = compare(before, after)
    assert [x["carrier"] for x in lines if x["fell"]] == ["Carrier B"]
    assert all(not x["fell"] for x in lines if x["carrier"] == "Carrier A")
