"""Per-carrier view of the search test (ops/retrieval_eval.py), the guardrail against overfitting: a
change is read carrier by carrier and split by split (ops/eval_splits.json), so a gain that sits in one
carrier, or a carrier that falls, shows. Read-only: it reads the outcome files the test wrote.

    uv run python -m ops.eval_report --after DIR [--before DIR] [--at 5]
"""

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ops.people_eval import SPLITS, split_of

Key = tuple[str, str, str]  # (split, carrier, mode)


def per_carrier(
    rows: Sequence[Mapping[str, Any]], splits: Mapping[str, Sequence[str]], at: int
) -> dict[Key, dict[str, float]]:
    """Recall@at per (split, carrier, mode), over text questions only, as the summary counts them."""
    groups: dict[Key, list[int | None]] = defaultdict(list)
    for r in rows:
        if not r.get("visual"):
            groups[(split_of(r["carrier"], splits), r["carrier"], r["mode"])].append(
                r["rank_intact"]
            )
    return {
        k: {
            "n": len(v),
            "recall": round(sum(1 for x in v if x is not None and x <= at) / len(v), 4),
        }
        for k, v in sorted(groups.items())
    }


def compare(
    before: Mapping[Key, Mapping[str, float]], after: Mapping[Key, Mapping[str, float]]
) -> list[dict[str, Any]]:
    """One line per (split, carrier, mode) in both; `fell` marks any carrier whose recall went down."""
    out = []
    for k in sorted(set(before) & set(after)):
        b, a = before[k]["recall"], after[k]["recall"]
        out.append({"split": k[0], "carrier": k[1], "mode": k[2], "n": after[k]["n"],
                    "before": b, "after": a, "change": round(a - b, 4), "fell": a < b})  # fmt: skip
    return out


def _load(run: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for f in sorted(run.glob("*_outcomes.jsonl")):  # dev, holdout, validation, sealed
        rows += [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
    return rows


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Search-test recall per carrier and split.")
    p.add_argument("--after", type=Path, required=True, help="a retrieval_eval --out directory")
    p.add_argument("--before", type=Path, help="an earlier one, to compare")
    p.add_argument("--at", type=int, default=5)
    p.add_argument("--splits", type=Path, default=SPLITS)
    a = p.parse_args(argv)
    splits = json.loads(a.splits.read_text())["splits"]
    after = per_carrier(_load(a.after), splits, a.at)
    if a.before is None:
        for (split, carrier, mode), m in after.items():
            print(f"{split:12} {carrier:30} {mode:16} n={m['n']:3}  recall@{a.at}={m['recall']}")
        return 0
    lines = compare(per_carrier(_load(a.before), splits, a.at), after)
    for x in lines:
        flag = "  FELL" if x["fell"] else ""
        print(f"{x['split']:12} {x['carrier']:30} {x['mode']:16} n={x['n']:3}  "
              f"{x['before']:.3f} -> {x['after']:.3f} ({x['change']:+.3f}){flag}")  # fmt: skip
    return 1 if any(x["fell"] for x in lines) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
