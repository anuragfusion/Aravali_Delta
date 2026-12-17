"""Read OUT/calls.jsonl and say what each model did, one count per line, each with its own run-to-run
spread (owner ruling 2026-12-09). There is no accuracy and no ranking here: the counts answer
different questions and are never added up. See core/chunking/reader_score.py for what each means.

    uv run python -m ops.bakeoff_report OUT [--empty-pages FILE] [--key FILE]  (an old class-list key: git show 90312f5:tests/golden/expected/hartford_class_list.json)
"""

import argparse
import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from core.chunking.reader_score import agreement, rate, spread

Call = dict[str, Any]


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _spread(per_repeat: list[float | None]) -> str:
    s = spread(per_repeat)
    if s is None:
        return f"spread n/a ({len(per_repeat)} repeat{'s' if len(per_repeat) != 1 else ''})"
    return f"±{100 * s:.1f}"


def _by_repeat(
    calls: list[Call], metric: Callable[[list[Call]], float | None]
) -> list[float | None]:
    runs: dict[int, list[Call]] = defaultdict(list)
    for c in calls:
        runs[c["repeat"]].append(c)
    return [metric(rows) for _, rows in sorted(runs.items())]


def _verify(rows: list[Call]) -> float | None:
    return rate(sum(c["verified"] for c in rows), sum(c["named"] for c in rows))


def _strict(rows: list[Call]) -> float | None:
    """Blank labels in the denominator as failures: a model that pads with blanks pays for them."""
    named = sum(c["named"] + c.get("empty", 0) for c in rows)
    return rate(sum(c["verified"] for c in rows), named)


def _reach(rows: list[Call]) -> float | None:
    return rate(sum(1 for c in rows if c["named"] > 0), len(rows))


def _line(label: str, value: str, per_repeat: list[float | None]) -> str:
    return f"    {label:<26}{value:<16}{_spread(per_repeat)}"


def _screen(calls: list[Call]) -> str:
    """The counts phase 1 may decide on: none of them depends on what a 'class' is."""
    errors = [str(c.get("error") or "") for c in calls if not c["ok"]]
    off = sum(e.startswith("OffSchemaError") for e in errors)
    cut = sum(e.startswith("OutputTruncatedError") for e in errors)
    ok = [c for c in calls if c["ok"]]
    blank = sum(c.get("empty", 0) for c in ok)
    return (f"    screen: off-schema {off}, truncated {cut}, crashed {len(errors) - off - cut}, "
            f"no output on {sum(c['named'] == 0 for c in ok)} of {len(ok)} pages, blank labels {blank}")  # fmt: skip


def _model_block(
    model: str, variant: str, calls: list[Call], empty: set[tuple[str, int]] | None
) -> list[str]:
    ok = [c for c in calls if c["ok"]]
    out = [f"  {model}  [{variant}]  failed {len(calls) - len(ok)} of {len(calls)} calls"]
    out.append(_screen(calls))
    out.append(_line("span verify rate", _pct(_verify(ok)), _by_repeat(ok, _verify)))
    out.append(_line("verify, blanks as failures", _pct(_strict(ok)), _by_repeat(ok, _strict)))
    out.append(_line("reach (pages with output)", _pct(_reach(ok)), _by_repeat(ok, _reach)))
    spacing = rate(sum(c["spacing_only"] for c in ok), sum(c["named"] for c in ok))
    out.append(f"    {'failed by spacing only':<26}{_pct(spacing)}")
    per = sum(c["named"] for c in ok) / len(ok) if ok else 0.0
    out.append(
        f"    {'labels named per page':<26}{per:.1f}  (granularity differs by model: never compare)"
    )
    used = sum(1 for c in ok if c["uncertain"] > 0)
    said = f"yes ({used} of {len(ok)} calls)" if used else "no"
    out.append(f"    uncertain used: {said}")
    conditions = sum(c.get("condition_items", 0) for c in ok)  # v3; absent in a v2 record
    out.append(f"    conditions named (not classes): {conditions}")
    if empty:
        asked = [c for c in ok if (c["file"], c["page"]) in empty]
        out.append(
            f"    empty on empty            {sum(1 for c in asked if c['named'] == 0)}/{len(asked)}"
        )
    else:
        out.append("    empty on empty            n/a: no page is confirmed empty (--empty-pages)")
    return out


def _agreement(model: str, variant: str, calls: list[Call], key: dict[str, list[str]]) -> list[str]:
    rows = [c for c in calls if c["ok"] and c["file"] in key and c["page"] == 2]
    if not rows:
        return []
    recalls = [agreement(key[c["file"]], c["verified_labels"]) for c in rows]
    r = rate(sum(1 for x, _ in recalls if x is not None and x >= 1), len(recalls))
    mean_recall = sum(x for x, _ in recalls if x is not None) / max(1, len(recalls))
    mean_prec = sum(p for _, p in recalls) / len(recalls)
    return [f"    agreement with current reader (its own output, not truth): recall {_pct(mean_recall)}, "
            f"precision {_pct(mean_prec)}, all classes found on {_pct(r)} of {len(rows)} guides"]  # fmt: skip


def _differences(calls: list[Call], top: int = 12) -> list[str]:
    pages: dict[tuple[str, int], dict[str, int]] = defaultdict(dict)
    for c in calls:
        if c["ok"]:
            pages[(c["file"], c["page"])][f"{c['model']}/{c['variant']}"] = c["named"]
    spread_of = sorted(
        ((max(v.values()) - min(v.values()), k) for k, v in pages.items() if len(v) > 1),
        reverse=True,
    )
    rows = [(d, k) for d, k in spread_of if d > 0 and d >= 0.3 * max(pages[k].values())]
    out = ["", "Pages where the models differ most (label these, before looking at any output):"]
    return out + [
        f"  {f} p{p}: classes named {sorted(pages[(f, p)].values())}" for _, (f, p) in rows[:top]
    ]


def format_report(calls: Iterable[Call], empty_pages: set[tuple[str, int]] | None = None,
                  key: dict[str, list[str]] | None = None) -> list[str]:  # fmt: skip
    groups: dict[tuple[str, str], list[Call]] = defaultdict(list)
    calls = list(calls)
    for c in calls:
        groups[(c["model"], c["variant"])].append(c)
    out = [f"{len(calls)} calls, ${sum(c['cost_usd'] for c in calls):.2f} spent", ""]
    for (model, variant), rows in sorted(groups.items()):
        out += _model_block(model, variant, rows, empty_pages)
        out += _agreement(model, variant, rows, key) if key else []
        out.append("")
    return out + _differences(calls)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument(
        "--empty-pages", type=Path, help="lines of `file:page`, confirmed empty by a person"
    )
    p.add_argument(
        "--key", type=Path, help="class lists of the current reader: agreement, not truth"
    )
    p.add_argument(
        "--labels",
        type=Path,
        help="owner's label counts (ops/bakeoff_labels.json): sections recall",
    )
    p.add_argument("--wrap", action="store_true", help="sections: score by the wrapped-label rule")
    a = p.parse_args()
    calls = [json.loads(x) for x in (a.out / "calls.jsonl").read_text().splitlines()]
    empty = None
    if a.empty_pages:
        empty = {
            (f, int(n))
            for f, n in (line.rsplit(":", 1) for line in a.empty_pages.read_text().split())
        }
    key = json.loads(a.key.read_text()) if a.key else None
    if any(str(c.get("reader")).startswith("sections-") for c in calls):
        from ops.bakeoff_recall import load_labels
        from ops.bakeoff_sections_report import format_sections_report, with_wrap_scores

        labels = load_labels(a.labels) if a.labels else None
        if a.wrap:
            calls = with_wrap_scores(calls)
            print(f"scored by the wrapped-label rule (B5): {len(calls)} lines carry score_wrap")
        print("\n".join(format_sections_report(calls, labels)))
        return
    print("\n".join(format_report(calls, empty, key)))


if __name__ == "__main__":
    main()
