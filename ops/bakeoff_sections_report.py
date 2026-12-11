"""The report for reader=sections-* lines of calls.jsonl: per (model, version), side by side, each count summed over pages and
each rate with its spread over repeated reads of the same page. No ranking, no winner, no single number.
Called by `ops.bakeoff_report` when the file holds sections lines."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from core.chunking.reader_score import rate, spread
from ops.bakeoff_recall import Key, Label, recall_lines
from ops.bakeoff_report import _pct

NOTES = (
    "NOTE: 4 of the 12 label pages are MATRIX pages (04, 05, 08, 09): recall is measured on the 8 non-matrix pages (351 classes), not on all 12 (471). Counts for pages 01, 02 and 09 are the owner's own.",
    "NOTE: labels were written with Claude's help; claude-haiku-4-5 is the same family. If haiku wins only inside the noise band, treat it as a tie.",
    "NOTE: the text+image verify rate is flattering (the model can copy from the text layer). Real fabrication shows on the image-only input.",
)
# (label, named field, verified field)
RATES = (
    ("classes verified", "classes_named", "classes_verified"),
    ("headings verified", "headings_named", "headings_verified"),
    ("statuses verified", "statuses_named", "statuses_verified"),
    ("row conditions verified", "row_conditions_named", "row_conditions_verified"),
    ("legend entries verified", "legend_entries", "legend_entries_verified"),
)


def _sum(rows: list[dict[str, Any]], f: str) -> int:
    return sum(r["score"][f] or 0 for r in rows)


def _page_spread(rows: list[dict[str, Any]], named: str, ver: str) -> str:
    """The widest half-range of the rate over repeated reads of one page; n/a with no page read twice."""
    pages: dict[tuple[str, int], list[float | None]] = defaultdict(list)
    for r in rows:
        pages[(r["sha"], r["page"])].append(rate(_sum([r], ver), _sum([r], named)))
    s = [x for v in pages.values() if (x := spread(v)) is not None]
    return f"spread ±{100 * max(s):.1f}" if s else "spread n/a (no page read twice)"


def _span(vals: list[int]) -> str:
    return f"(range {min(vals)}-{max(vals)})"


def _complete(calls: list[dict[str, Any]]) -> tuple[dict[int, list[dict[str, Any]]], int]:
    """The repeats that have a line for EVERY page of the set, and how many repeats were seen."""
    pages = {(c["sha"], c["page"]) for c in calls}
    by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in calls:
        by[c["repeat"]].append(c)
    full = {r: v for r, v in sorted(by.items()) if {(c["sha"], c["page"]) for c in v} == pages}
    return full, len(by)


def _read_ok(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in rows if c["ok"] and not c["score"]["unread"]]


def _count_line(label: str, vals: list[int]) -> str:
    return f"    {label:<26}{' '.join(map(str, vals))}  {_span(vals)}"


def _block(
    model: str, reader: str, inp: str, calls: list[dict[str, Any]], labels: dict[Key, Label] | None
) -> list[str]:
    ok = _read_ok(calls)
    full, seen = _complete(calls)
    out = [f"  {model}  {reader}  {inp}  {len(calls)} reads, {len(ok)} fully read"]
    out.append(f"    repeats complete: {len(full)} of {seen}"
               + (f" (the other {seen - len(full)} lack a page and are not counted)"
                  if len(full) < seen else ""))  # fmt: skip
    for label, named, ver in RATES:
        n, v = _sum(ok, named), _sum(ok, ver)
        out.append(f"    {label:<26}{v}/{n}  {_pct(rate(v, n)):<8}{_page_spread(ok, named, ver)}")
        if full:
            per = [(_sum(_read_ok(r), ver), _sum(_read_ok(r), named)) for r in full.values()]
            out.append(f"      per repeat  {' '.join(f'{v_}/{n_}' for v_, n_ in per)}  "
                       + _span([v_ for v_, _ in per]))  # fmt: skip
    if full:
        rs = list(full.values())
        out.append(_count_line("null headings", [_sum(_read_ok(r), "headings_null") for r in rs]))
        out.append(
            _count_line("blank entries dropped", [_sum(_read_ok(r), "dropped_blank") for r in rs])
        )
        out.append(_count_line("unread pages", [len(r) - len(_read_ok(r)) for r in rs]))
        if labels:
            out += recall_lines([c for r in rs for c in r], labels)
    for c in calls:
        why = c["error"] if not c["ok"] else c["score"]["failure"]
        if why:
            out.append(f"    unread: {c['file']} p{c['page']} r{c['repeat']}: {why}")
    return out


def format_sections_report(
    calls: Iterable[dict[str, Any]], labels: dict[Key, Label] | None = None
) -> list[str]:
    rows = [c for c in calls if str(c.get("reader")).startswith("sections-")]
    out = [*NOTES, "", f"{len(rows)} reads, ${sum(c['cost_usd'] for c in rows):.2f} spent", ""]
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for c in rows:
        groups[(c["model"], c["reader"], c.get("input", "text+image"))].append(c)
    for (model, reader, inp), g in sorted(groups.items()):
        out += _block(model, reader, inp, g, labels) + [""]
    return out


def with_wrap_scores(calls: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """`--wrap`: score every line by the wrapped-label rule (B5). A line read before `score_wrap`
    existed is dropped, never scored by the old rule under the new name."""
    return [c | {"score": c["score_wrap"]} for c in calls if "score_wrap" in c]
