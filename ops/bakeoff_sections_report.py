"""The report for reader=sections-* lines of calls.jsonl: per (model, version), side by side, each count summed over pages and
each rate with its spread over repeated reads of the same page. No ranking, no winner, no single number.
Called by `ops.bakeoff_report` when the file holds sections lines."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from core.chunking.reader_score import rate, spread
from ops.bakeoff_report import _pct

NOTES = (
    "NOTE: labels were written with Claude's help; claude-haiku-4-5 is the same family. If haiku wins only inside the noise band, treat it as a tie and decide on abstention, fabrication on image-only pages, and the conditions verify rate.",
    "NOTE: page counts for label pages 01, 02 and 09 are counted by the owner, not by this report.",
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


def _block(model: str, reader: str, calls: list[dict[str, Any]]) -> list[str]:
    ok = [c for c in calls if c["ok"] and not c["score"]["unread"]]
    out = [f"  {model}  {reader}  {len(calls)} reads, {len(ok)} fully read"]
    for label, named, ver in RATES:
        n, v = _sum(ok, named), _sum(ok, ver)
        out.append(f"    {label:<26}{v}/{n}  {_pct(rate(v, n)):<8}{_page_spread(ok, named, ver)}")
    out.append(f"    {'null headings':<26}{_sum(ok, 'headings_null')}")
    out.append(f"    {'blank entries dropped':<26}{_sum(ok, 'dropped_blank')}")
    for c in calls:
        why = c["error"] if not c["ok"] else c["score"]["failure"]
        if why:
            out.append(f"    unread: {c['file']} p{c['page']} r{c['repeat']}: {why}")
    return out


def format_sections_report(calls: Iterable[dict[str, Any]]) -> list[str]:
    rows = [c for c in calls if str(c.get("reader")).startswith("sections-")]
    out = [*NOTES, "", f"{len(rows)} reads, ${sum(c['cost_usd'] for c in rows):.2f} spent", ""]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for c in rows:
        groups[(c["model"], c["reader"])].append(c)
    for (model, reader), g in sorted(groups.items()):
        out += _block(model, reader, g) + [""]
    return out
