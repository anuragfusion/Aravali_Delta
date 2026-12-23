"""Test only: the edge cases, each with the behaviour we expect, run through the test assistant.

`uv run python -m ops.edge_report [--regular]` writes .dev/reports/<time>.md with two parts kept
apart: the regular cases (the draft expected answer against the tool's, from the newest harness
run, rerun first with --regular) and the edge cases (expected behaviour against what happened).
An expectation here is behaviour (intent, route, state, every carrier the tables hold, a line code
writes), never an appetite answer: that comes only from a person reading the guide."""

import asyncio
import csv
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from ops.answer_check import UNCONFIRMED
from ops.answer_harness import Row, latest, load_cases, run_all, summary
from ops.answer_lab import (
    Lab,
    Reference,
    Understood,
    _domestic,
    fetch_reference,
    fetch_verdicts,
    validate,
)  # fmt: skip
from ops.answer_lines import fetch_lines
from ops.assistant import Assistant

CASES = Path("ops/edge_cases.csv")
REPORTS = Path(".dev/reports")


@dataclass(frozen=True)
class EdgeCase:
    id: str
    group: str
    question: str
    earlier: str
    expect: str
    why: str
    gap: str  # empty when it should pass now; else the step that fixes it


@dataclass
class Outcome:
    status: dict[str, Any] = field(default_factory=dict)
    table: set[str] = field(default_factory=set)  # carriers in the code-written table
    unconfirmed: int = 0  # sources labelled "state not confirmed"
    carrier: list[str] = field(default_factory=list)
    general: list[str] = field(default_factory=list)
    asked: bool = False
    error: str = ""
    unplaced: int = 0  # verdicts that reached the page without placement (invariant 13)
    unlinked: int = 0  # cited pages that reached the page with no link to the page


Check = Callable[[str, Outcome, set[str]], tuple[bool, str]]


def _said(o: Outcome) -> str:
    return " ".join(o.carrier + o.general).lower()


def _field(key: str) -> Check:
    return lambda want, o, _: (str(o.status.get(key)) == want, str(o.status.get(key)))


def _missing(want: str, o: Outcome, sql: set[str]) -> tuple[bool, str]:
    gone = sorted(sql - o.table)
    return not gone, f"{len(o.table)} in table, {len(sql)} in SQL" + (f"; missing {gone}" if gone else "")  # fmt: skip


CHECKS: dict[str, Check] = {
    "intent": _field("intent"),
    "route": _field("route"),
    "carrier": _field("carrier"),
    "not_route": lambda w, o, _: (o.status.get("route") != w, str(o.status.get("route"))),
    "state": lambda w, o, _: (w in o.status.get("states", ()), ", ".join(o.status.get("states", ())) or "none"),
    "ignored": lambda w, o, _: (w in o.status.get("ignored", ()), ", ".join(o.status.get("ignored", ())) or "nothing flagged"),
    "says": lambda w, o, _: (w.lower() in _said(o), "said" if w.lower() in _said(o) else "not said"),
    "not_says": lambda w, o, _: (w.lower() not in _said(o), "not said" if w.lower() not in _said(o) else "said"),
    "no_general": lambda w, o, _: (not o.general, f"{len(o.general)} general lines"),
    "no_unconfirmed": lambda w, o, _: (not o.unconfirmed, f"{o.unconfirmed} sources not confirmed for it"),
    "asks": lambda w, o, _: (o.asked, "asked back" if o.asked else "did not ask"),
    "all_carriers": _missing,
    "line": lambda w, o, _: (w in o.status.get("lines", ()), ", ".join(o.status.get("lines", ())) or "no line"),
    "no_line": lambda w, o, _: (not o.status.get("lines"), ", ".join(o.status.get("lines", ())) or "no line"),
    "phrase": lambda w, o, _: (any(w.lower() in p.lower() for p in o.status.get("phrases", ())), ", ".join(o.status.get("phrases", ())) or "none"),
    "inferred": lambda w, o, _: (w in o.status.get("inferred", ()), ", ".join(o.status.get("inferred", ())) or "none"),
    "no_ask": lambda w, o, _: (not o.asked, "asked back" if o.asked else "did not ask"),
    "stops": lambda w, o, _: (o.status.get("route") == "ask", f"route {o.status.get('route')}"),
    "placed": lambda w, o, _: (not o.unplaced, f"{o.unplaced} verdicts without licence and appointment"),
    "linked": lambda w, o, _: (not o.unlinked, f"{o.unlinked} cited pages without a link"),
}  # fmt: skip


def check(expect: str, o: Outcome, sql: set[str]) -> list[tuple[str, bool, str]]:
    """Pure. One (expectation, passed, what happened) per `;`-separated part of `expect`."""
    out = []
    for part in filter(None, (p.strip() for p in expect.split(";"))):
        key, _, want = part.partition("=")
        rule = CHECKS.get(key)
        out.append((part, *(rule(want, o, sql) if rule else (False, f"no check called {key}"))))
    return out


def load_edge_cases(path: Path = CASES) -> list[EdgeCase]:
    with path.open(newline="") as f:
        return [EdgeCase(**r) for r in csv.DictReader(f)]


async def run_one(assistant: Assistant, case: EdgeCase) -> Outcome:
    o = Outcome()
    async for e in assistant.ask(case.question, (case.earlier,) if case.earlier else ()):
        d = e.data
        if e.kind == "status":
            o.status = d
        elif e.kind == "source":
            o.unconfirmed += d["state_note"].startswith(UNCONFIRMED)
            if d["sid"][0] in "VL":
                o.table.add(d["carrier"])
            o.unplaced += d["sid"][0] == "V" and not d["placement"]
            o.unlinked += "page " in d["where"] and not d["link"]
        elif e.kind in ("carrier", "general"):
            getattr(o, e.kind).append(d["text"])
        o.asked |= e.kind == "ask"
        o.error = d["text"] if e.kind == "error" else o.error
    return o


async def sql_carriers(o: Outcome, ref: Reference) -> set[str]:
    """Every carrier the tables hold for this reading, read with no cap: the table must show them all."""
    s = o.status
    said = {"carrier": s["carrier"], "states": list(s["states"]), "lines": list(s["lines"])}
    u = Understood(
        **said, class_phrases=list(s["phrases"]), intent="list_carriers", intent_sure=True
    )
    a = validate(u, ref)
    who = (ref.carriers[a.carrier],) if a.carrier else ()
    names = {str(i): n for n, i in ref.carriers.items()}
    found, licensed = await fetch_verdicts(a, who, names, ref, None)
    states = a.states or licensed
    if a.wants_lines and states:
        found += await fetch_lines(who, a.lines, states, _domestic(states))
    return {x.carrier for x in found}


def result(case: EdgeCase, checks: list[tuple[str, bool, str]], error: str) -> str:
    ok = not error and all(passed for _, passed, _ in checks)
    if case.gap:
        return f"PASSES EARLY ({case.gap})" if ok else f"KNOWN GAP ({case.gap})"
    return "PASS" if ok else "FAIL"


async def run_edges(http: httpx.AsyncClient) -> list[tuple[EdgeCase, Outcome, list[tuple[str, bool, str]]]]:  # fmt: skip
    assistant, ref, done = Assistant(http), await fetch_reference(), {}
    out = []
    for case in load_edge_cases():  # one at a time: the page's own pace, and the budget is shared
        key = (case.question, case.earlier)
        if key not in done:
            done[key] = await run_one(assistant, case)
        o = done[key]
        needs_sql = "all_carriers" in case.expect and o.status
        sql = await sql_carriers(o, ref) if needs_sql else set()
        out.append((case, o, check(case.expect, o, sql)))
        print(f"{case.id:9} {result(case, out[-1][2], o.error)}", flush=True)
    return out


def _cell(text: str, most: int = 160) -> str:
    text = " ".join(text.split()).replace("|", "/")
    return text if len(text) <= most else text[: most - 1] + "…"


def render_regular(rows: list[Row]) -> list[str]:
    by_q: dict[str, dict[str, Row]] = {}
    for r in rows:
        by_q.setdefault(r.question, {})[r.mode] = r
    counts = {m: dict(c) for m, c in summary(rows).items()}
    out = ["## Part 1: regular cases (draft expected answers, graded by code)", "", f"Totals: {counts}", "",
           "| # | Question | Expected (draft) | A | B | The tool's answer (B) |", "|---|---|---|---|---|---|"]  # fmt: skip
    for i, (q, m) in enumerate(by_q.items(), 1):
        a, b = m.get("A"), m.get("B")
        said = " / ".join(b.answer[:2]) if b and b.answer else "(nothing)"
        expected = b.expected if b else a.expected if a else ""
        out.append(f"| {i} | {_cell(q, 90)} | {_cell(expected, 60)} | {a.grade if a else '-'} | {b.grade if b else '-'} | {_cell(said)} |")  # fmt: skip
    return out


def _reading(o: Outcome) -> str:
    """What the model read: two runs of one question can differ here, and the counts follow it."""
    s = o.status
    return f"read as {s.get('intent')}, {', '.join(s.get('states', ())) or 'no state'}, lines {', '.join(s.get('lines', ())) or 'any'}, phrases {', '.join(s.get('phrases', ())) or 'none'}"  # fmt: skip


def render_edges(results: list[tuple[EdgeCase, Outcome, list[tuple[str, bool, str]]]]) -> list[str]:
    tally: dict[str, int] = {}
    lines = ["| ID | Question | The edge case | Expected | What happened | Result |", "|---|---|---|---|---|---|"]  # fmt: skip
    for case, o, checks in results:
        r = result(case, checks, o.error)
        tally[r.split(" (")[0]] = tally.get(r.split(" (")[0], 0) + 1
        got = "; ".join(f"{'✓' if ok else '✗'} {part}: {seen}" for part, ok, seen in checks)
        got = f"{_reading(o)} — {got}" if o.status else got
        q = case.question + (f" (after: {case.earlier})" if case.earlier else "")
        lines.append(f"| {case.id} | {_cell(q, 90)} | {_cell(case.why, 120)} | {case.expect} | {_cell(o.error or got, 520)} | {r} |")  # fmt: skip
    return [
        "## Part 2: edge cases (expected behaviour, checked by code)",
        "",
        f"Totals: {tally}",
        "",
        *lines,
    ]


async def main(rerun_regular: bool) -> Path:
    async with httpx.AsyncClient(timeout=120) as http:
        if rerun_regular:
            await run_all(Lab(http), load_cases(), [])
        edges = await run_edges(http)
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{datetime.now(UTC):%Y%m%dT%H%M%S}.md"
    body = ["# Test assistant report", "", *render_regular(latest()), "", *render_edges(edges), ""]
    path.write_text("\n".join(body))
    return path


if __name__ == "__main__":
    print(asyncio.run(main("--regular" in sys.argv)))
