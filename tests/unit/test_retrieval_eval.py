"""The answer-accuracy test's pure parts (ops/retrieval_eval.py): loading the questions, finding the
evidence in a hit, and the Recall@k summary. Neutral words; no appetite content."""

import json
from pathlib import Path

import pytest

from ops.retrieval_eval import (
    EvalQuestion,
    Outcome,
    evidence,
    first_ranks,
    load_questions,
    summarise,
)

pytestmark = pytest.mark.unit
QUOTE = "Alpha beta gamma delta"


def outcome(rank_intact: int | None, rank_garbled: int | None, **kw: object) -> Outcome:
    base: dict[str, object] = {
        "id": "q1", "mode": "carrier", "split": "dev", "carrier": "Carrier A", "visual": False,
        "rank_intact": rank_intact, "rank_garbled": rank_garbled, "hits": 10,
    }  # fmt: skip
    base.update(kw)
    return Outcome(**base)  # type: ignore[arg-type]


def test_questions_load_with_every_field(tmp_path: Path) -> None:
    row = {"id": "q1", "carrier": "Carrier A", "file": "a.pdf", "page": 2, "area": "geography",
           "visual": False, "split": "dev", "question": "Where?", "quote": QUOTE}  # fmt: skip
    path = tmp_path / "q.jsonl"
    path.write_text(json.dumps(row) + "\n\n")
    assert load_questions(path) == [EvalQuestion(**row)]  # type: ignore[arg-type]


def test_the_shipped_questions_load_and_are_split_in_two() -> None:
    qs = load_questions(Path("ops/eval_questions.jsonl"))
    assert len({q.id for q in qs}) == len(qs) and {q.split for q in qs} == {"dev", "holdout"}


def test_a_hit_holding_the_quote_whole_is_intact() -> None:
    assert evidence(QUOTE, "Heading > Text intro alpha beta, gamma delta end") == "intact"


def test_a_hit_holding_every_word_out_of_order_is_garbled() -> None:
    assert evidence(QUOTE, "delta and gamma, then beta after alpha") == "garbled"


def test_a_quoted_list_is_intact_when_every_item_is_whole_in_any_order() -> None:
    """A fact quoting items from different columns ("A / B / C") was never one string on the page."""
    listed = "Alpha one / Beta two / Gamma three"
    assert evidence(listed, "Gamma three, then Alpha one and Beta two") == "intact"
    assert evidence(listed, "Gamma three and one Alpha, Beta two") == "garbled"


def test_a_quoted_table_row_is_intact_when_every_cell_is_whole_in_any_order() -> None:
    """A row quoted cell by cell ("A | B | C") was never one string either: a table is stored in its own
    reading order (by column, or with labels between cells). Same rule as a quoted list."""
    row = "Alpha one | Beta | $4,500,000"
    assert evidence(row, "Beta: $4,500,000 for Alpha one") == "intact"
    assert evidence(row, "Alpha one and Beta, $4,500") is None  # a cell missing: no evidence
    assert evidence(row, "Alpha Beta one $4,500,000") == "garbled"  # a cell broken apart


def test_quoted_rows_joined_by_a_semicolon_are_intact_only_when_every_cell_is_whole() -> None:
    rows = "Alpha one | Target; Beta two | Acceptable"
    assert evidence(rows, "Target: Alpha one. Acceptable: Beta two") == "intact"
    assert evidence(rows, "Target: Alpha one") is None


def test_a_hit_missing_a_word_holds_no_evidence() -> None:
    assert evidence(QUOTE, "alpha beta gamma") is None


def test_first_ranks_are_one_based_and_separate_for_whole_and_scattered() -> None:
    texts = ["nothing here", "delta gamma beta alpha", "alpha beta gamma delta"]
    assert first_ranks(QUOTE, texts) == (3, 2)
    assert first_ranks(QUOTE, ["none", "none"]) == (None, None)


def test_summary_gives_recall_at_k_per_split_and_mode_without_visual_questions() -> None:
    outs = [
        outcome(1, 1),
        outcome(4, 2, id="q2"),
        outcome(None, 7, id="q3"),
        outcome(None, None, id="q4"),
        outcome(None, None, id="q5", visual=True),  # read from a mark: reported apart
    ]
    s = summarise(outs, k=10)["dev/carrier"]
    assert s["n"] == 4 and s["visual_n"] == 1
    assert (s["recall@1"], s["recall@5"], s["recall@10"]) == (0.25, 0.5, 0.5)
    assert s["recall@5_any_order"] == 0.5 and s["recall@10_any_order"] == 0.75
    assert s["mrr@10"] == pytest.approx((1 + 1 / 4) / 4)


def test_summary_keeps_modes_and_splits_apart() -> None:
    outs = [outcome(1, 1), outcome(None, None, mode="state"), outcome(1, 1, split="holdout")]
    s = summarise(outs, k=5)
    assert s["dev/carrier"]["recall@5"] == 1.0 and s["dev/state"]["recall@5"] == 0.0
    assert s["holdout/carrier"]["n"] == 1


def test_each_mode_sends_its_own_filters_and_open_sends_neither_carrier_nor_state() -> None:
    from uuid import UUID

    from ops.retrieval_eval import ALL_MODES, MODES, mode_filters

    car = UUID(int=1)
    assert mode_filters("carrier", "US-TX", car) == ((), (car,), False)
    assert mode_filters("state", "US-TX", car) == (("US-TX",), (car,), False)
    assert mode_filters("state+unstated", "US-TX", car) == (("US-TX",), (car,), True)
    assert mode_filters("open", "US-TX", car) == (
        (),
        (),
        False,
    )  # what a person gets with empty boxes
    assert "open" not in MODES and set(MODES) < set(ALL_MODES)  # opt-in: old runs stay comparable
