"""What a batch read says, counted two ways. No ranking and no single score.

    uv run python -m ops.read_documents_batch_report OUT [OUT2]

"speaks" (a): the document has at least one verified class. (b): at least one row (a class with a
printed line of business). With two runs: per document, both / only run 1 / only run 2 / neither.
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

Line = dict[str, Any]
TESTS = (("classes", "verified_classes"), ("rows", "rows"))


def load(out: Path) -> dict[str, Line]:
    """Summary lines by document; a later line for a document replaces an earlier one."""
    lines = (json.loads(x) for x in (out / "summary.jsonl").read_text().splitlines())
    return {x["document_id"]: x for x in lines}


def _speaks(line: Line, key: str) -> bool:
    return int(line.get(key, 0)) >= 1


def show_run(out: Path) -> None:
    lines = load(out)
    read = [x for x in lines.values() if "refused" not in x]
    print(f"== {out}")
    unread = sum(bool(x["unread_pages"]) for x in read)
    print(
        f"documents read: {len(read)}  refused: {len(lines) - len(read)}  with unread pages: {unread}"
    )
    a, b = (sum(_speaks(x, k) for x in read) for _, k in TESTS)
    print(f"speaks (>=1 verified class): {a}  (>=1 row): {b}")
    carriers: dict[str, list[Line]] = {}
    for x in read:
        carriers.setdefault(x.get("carrier") or "(unknown)", []).append(x)
    for name, xs in sorted(carriers.items()):
        c, r = (sum(_speaks(x, k) for x in xs) for _, k in TESTS)
        print(f"  {name} classes={c}/{len(xs)} rows={r}/{len(xs)}")
    reasons: Counter[str] = Counter()
    for x in read:
        reasons.update(x.get("unverified", {}))
    print("unverified reasons:")
    for reason, n in sorted(reasons.items()):
        print(f"  {reason}: {n}")
    print(f"pages unread: {sum(len(x['unread_pages']) for x in read)}")
    print(f"cost_usd: {sum((Decimal(str(x.get('cost_usd', 0))) for x in read), Decimal(0))}")
    print("levels are all unknown: no legend is confirmed yet")


def compare(one: dict[str, Line], two: dict[str, Line]) -> None:
    both = [i for i in one if i in two and "refused" not in one[i] and "refused" not in two[i]]
    print(f"== compared: {len(both)} documents read in both runs")
    for name, key in TESTS:
        c: Counter[str] = Counter()
        for i in both:
            x, y = _speaks(one[i], key), _speaks(two[i], key)
            c["both" if x and y else "only_run1" if x else "only_run2" if y else "neither"] += 1
        print(
            f"{name}: both={c['both']} only_run1={c['only_run1']} "
            f"only_run2={c['only_run2']} neither={c['neither']}"
        )


def main(argv: list[str]) -> None:
    outs = [Path(x) for x in argv]
    for o in outs:
        show_run(o)
    if len(outs) == 2:
        compare(load(outs[0]), load(outs[1]))


if __name__ == "__main__":
    main(sys.argv[1:])
