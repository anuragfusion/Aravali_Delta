"""The class-question test, retrieval stage (owner, 2026-12-15): "who writes <line> for <business> in
<state>", no carrier named (ops/eval_class_questions_<split>.jsonl, built by ops/draft_class_questions.py).

Each question is searched as the console sends it with only the state read: that state, no carrier, k
hits, and the chunks of guides naming no states apart (ADR 0052). A hit is a chunk of a carrier that
prints one of the question's answer names, holding the name whole, not excluded for that state
(ops/class_questions.is_hit). Reported per list (the state's matches, which a person sees first, and the
guides naming none) as recall at 1 and 5, `either@5` (in the top 5 of either list), and the share of the
findable answer carriers seen in the two lists. Broad questions (more than 8 answer names) apart. Read-only;
prints totals, never a question.

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.class_eval --out DIR [--k 10] [--order topic] Q.jsonl ...
"""

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from core.config.settings import get_settings
from core.models.search import ORDERS, Hit, Order
from ops.class_questions import is_hit
from ops.draft_class_questions import Search, _with_search

LISTS = ("main", "apart")
BROAD = 8  # more answer names than this: a broad question (the console offers, not fills)


def _first(
    search: Search, answers: dict[str, set[str]], hits: Sequence[Hit]
) -> tuple[int | None, set[str]]:
    rank, seen = None, set()
    for i, h in enumerate(hits, 1):
        car = search.carrier(h)
        if is_hit(answers, car, f"{h.display_path} {h.text}", h.jurisdiction_match):
            rank = rank or i
            seen.add(car or "")
    return rank, seen


async def score(
    search: Search, q: dict[str, Any], k: int, order: Order = "state"
) -> dict[str, Any]:
    """`main` is the list a person sees first: with order "topic" (ADR 0063), the one list."""
    answers = {a["label"]: set(a["carriers"]) for a in q["answers"]}
    findable = {c for a in q["answers"] for c in a["findable"]}
    main, apart = await search.lists(q["question"], (q["state"],), None, k, order)
    ranks = {}
    ranks["main"], seen_main = _first(search, answers, main)
    ranks["apart"], seen_apart = _first(search, answers, apart)
    seen = seen_main | seen_apart
    return {"id": q["id"], "split": q["split"], "style": q["style"], "label_in_question": q["label_in_question"], "names": len(answers),
            **{f"rank_{n}": ranks[n] for n in LISTS},
            "coverage": len(seen & findable) / len(findable) if findable else None}  # fmt: skip


def _recall(rows: Sequence[dict[str, Any]], key: str, at: int) -> float:
    return round(100 * sum(1 for r in rows if (r[key] or 99) <= at) / len(rows), 1) if rows else 0.0


def summarise(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, float]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r["split"]].append(r)
        groups[f"{r['split']}/{r['style']}"].append(r)
        if r["names"] > BROAD:
            groups[f"{r['split']}/broad"].append(r)
        if r["label_in_question"]:
            groups[f"{r['split']}/printed name in question"].append(r)
    out = {}
    for name, g in sorted(groups.items()):
        cov = [r["coverage"] for r in g if r["coverage"] is not None]
        out[name] = {"n": len(g), **{f"{n}@{at}": _recall(g, f"rank_{n}", at) for n in LISTS for at in (1, 5)},
                     "either@5": round(100 * sum(1 for r in g if min(r["rank_main"] or 99, r["rank_apart"] or 99) <= 5)
                                       / len(g), 1),
                     "carriers_seen": round(100 * sum(cov) / len(cov), 1) if cov else 0.0}  # fmt: skip
    return out


async def run(args: argparse.Namespace) -> int:
    qs = [json.loads(x) for p in args.questions for x in p.read_text().splitlines() if x.strip()]
    rows: list[dict[str, Any]] = []

    async def body(search: Search) -> None:
        for i in range(0, len(qs), 8):
            rows.extend(
                await asyncio.gather(*(score(search, q, args.k, args.order) for q in qs[i : i + 8]))
            )

    await _with_search(get_settings(), body)
    summary = summarise(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "outcomes.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(f"{'':34} {'n':>4}  main@1 main@5  apart@1 apart@5  either@5  carriers seen")
    for name, m in summary.items():
        print(f"{name:34} {m['n']:>4}  {m['main@1']:6} {m['main@5']:6}  {m['apart@1']:7} {m['apart@5']:7}"
              f"  {m['either@5']:8}  {m['carriers_seen']:6}")  # fmt: skip
    return 0


def parse(argv: Iterable[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Recall of the real search on the class questions.")
    p.add_argument("questions", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--k", type=int, default=10)
    p.add_argument("--order", choices=ORDERS, default="state", help="ADR 0063")
    return p.parse_args(list(argv))


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
