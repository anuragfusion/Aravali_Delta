"""Recall against the owner's label COUNTS (a count proxy, not a name match) and abstention as a PAIR.
Fictitious files and counts: no appetite content."""

import json
from pathlib import Path
from typing import Any

from ops.bakeoff_recall import Label, load_labels, recall_lines

LABELS = {
    ("list.pdf", 1): Label(classes=10, matrix=False),
    ("grid.pdf", 1): Label(classes=4, matrix=True),
    ("empty.pdf", 1): Label(classes=0, matrix=False),
}


def _row(file: str, repeat: int, named: int, verified: int, unread: bool = False) -> dict[str, Any]:
    return {"file": file, "page": 1, "sha": file, "repeat": repeat, "ok": True,
            "score": {"classes_named": named, "classes_verified": verified, "unread": unread}}  # fmt: skip


def _set(repeat: int, list_v: int, grid_v: int, empty_n: int) -> list[dict[str, Any]]:
    return [_row("list.pdf", repeat, list_v, list_v), _row("grid.pdf", repeat, grid_v, grid_v),
            _row("empty.pdf", repeat, empty_n, 0)]  # fmt: skip


def test_recall_is_on_non_matrix_pages_only_and_capped_at_the_label_count() -> None:
    text = "\n".join(recall_lines(_set(1, 7, 9, 0) + _set(2, 12, 0, 0), LABELS))
    # repeat 1: 7 of 10; repeat 2: 12 named is capped at 10 and the 2 extra are shown, not counted
    assert "recall (non-matrix, 10 classes)  7/10 10/10  (range 7-10)" in text
    assert "over label (non-matrix)  0 2" in text
    assert "recall (matrix, 4 classes)  4/4 0/4  (range 0-4)" in text


def test_abstention_is_a_pair_and_a_model_that_says_nothing_fails_the_filled_half() -> None:
    silent = _set(1, 0, 0, 0)
    text = "\n".join(recall_lines(silent, LABELS))
    assert "empty pages left empty    1/1" in text
    assert "filled pages answered     0/1" in text


def test_a_class_named_on_an_empty_page_fails_the_empty_half() -> None:
    text = "\n".join(recall_lines(_set(1, 5, 0, 3), LABELS))
    assert "empty pages left empty    0/1" in text
    assert "filled pages answered     1/1" in text


def test_an_unread_page_is_a_miss_never_an_abstention() -> None:
    rows = [_row("list.pdf", 1, 0, 0, unread=True), _row("grid.pdf", 1, 4, 4),
            _row("empty.pdf", 1, 0, 0, unread=True)]  # fmt: skip
    text = "\n".join(recall_lines(rows, LABELS))
    assert "recall (non-matrix, 10 classes)  0/10" in text
    assert "empty pages left empty    0/1 (1 unread)" in text
    assert "filled pages answered     0/1 (1 unread)" in text


def test_pages_without_a_label_are_ignored_and_the_proxy_is_said() -> None:
    text = "\n".join(recall_lines(_set(1, 7, 4, 0) + [_row("other.pdf", 1, 50, 50)], LABELS))
    assert "count proxy" in text and "7/10" in text


def test_the_committed_label_file_matches_the_owner_totals(tmp_path: Path) -> None:
    labels = load_labels(Path("ops/bakeoff_labels.json"))
    assert len(labels) == 12
    assert sum(x.classes for x in labels.values() if not x.matrix) == 351
    assert sum(x.classes for x in labels.values()) == 471
    assert [k for k, x in labels.items() if x.classes == 0] == [
        ("aviation-overview-and-contact-sheet.pdf", 2)
    ]
    p = tmp_path / "l.json"
    p.write_text(
        json.dumps({"pages": [{"file": "a.pdf", "page": 1, "classes": 3, "matrix": True}]})
    )
    assert load_labels(p) == {("a.pdf", 1): Label(3, True)}
