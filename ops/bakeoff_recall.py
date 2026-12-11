"""Recall against the owner's label COUNTS, and abstention as a PAIR (empty page left empty AND a filled
page answered): a reader that says nothing scores perfectly on fabrication, so neither half is shown alone.

Recall is a COUNT PROXY: calls.jsonl keeps counts, not names, so per page it is min(verified, label);
a model that splits one printed class into two is over-counted here, and the excess is shown, never
added. Matrix pages are kept apart (owner: recall on the 8 non-matrix pages). An unread page is a miss,
never an abstention."""

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Label:
    classes: int
    matrix: bool


Key = tuple[str, int]


def load_labels(path: Path) -> dict[Key, Label]:
    pages = json.loads(path.read_text())["pages"]
    return {(p["file"], int(p["page"])): Label(int(p["classes"]), bool(p["matrix"])) for p in pages}


def _read(r: dict[str, Any]) -> bool:
    return bool(r["ok"]) and not r["score"]["unread"]


def _verified(r: dict[str, Any]) -> int:
    return int(r["score"]["classes_verified"] or 0) if _read(r) else 0


def _recall(rows: list[dict[str, Any]], labels: dict[Key, Label], matrix: bool) -> list[str]:
    pages = {k: x for k, x in labels.items() if x.matrix == matrix and x.classes > 0}
    total = sum(x.classes for x in pages.values())
    by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if (r["file"], r["page"]) in pages:
            by[r["repeat"]].append(r)
    if not by or not total:
        return []
    got, over = [], []
    for rs in (by[k] for k in sorted(by)):
        got.append(sum(min(_verified(r), pages[(r["file"], r["page"])].classes) for r in rs))
        over.append(sum(max(0, _verified(r) - pages[(r["file"], r["page"])].classes) for r in rs))
    name = "matrix" if matrix else "non-matrix"
    return [
        f"    recall ({name}, {total} classes)  {' '.join(f'{g}/{total}' for g in got)}  "
        f"(range {min(got)}-{max(got)})",
        f"      over label ({name})  {' '.join(map(str, over))}",
    ]


def _pair_half(label: str, rows: list[dict[str, Any]], passed: Any) -> str:
    unread = sum(not _read(r) for r in rows)
    ok = sum(_read(r) and passed(r) for r in rows)
    return f"    {label:<26}{ok}/{len(rows)}" + (f" ({unread} unread)" if unread else "")


def recall_lines(rows: list[dict[str, Any]], labels: dict[Key, Label]) -> list[str]:
    mine = [r for r in rows if (r["file"], r["page"]) in labels]
    empty = [r for r in mine if labels[(r["file"], r["page"])].classes == 0]
    filled = [
        r for r in mine if not labels[(r["file"], r["page"])].matrix
        and labels[(r["file"], r["page"])].classes > 0
    ]  # fmt: skip
    return [
        "    -- against the owner's label counts (count proxy: min(verified, label) per page) --",
        *_recall(mine, labels, matrix=False),
        *_recall(mine, labels, matrix=True),
        _pair_half("empty pages left empty", empty, lambda r: not r["score"]["classes_named"]),
        _pair_half("filled pages answered", filled, lambda r: _verified(r) > 0),
    ]
