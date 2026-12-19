"""Dev page: ask in plain English, read a checked answer, keep your own questions and run them all.

    Served with the assistant: see ops/assistant_ui.py      # http://127.0.0.1:8050/ask

This machine only, no login: never deploy it. Asking spends from the shared test budget (answer_lab)."""

import asyncio
from html import escape as esc
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.llm.errors import GatewayError
from ops.answer_check import UNCONFIRMED, Checked, Source, grade, split_at
from ops.answer_harness import (
    MODES,
    Row,
    add_case,
    latest,
    load_cases,
    remove_case,
    run_all,
    summary,
)  # fmt: skip
from ops.answer_lab import BUDGET_USD, BudgetError, Lab, Result, spent
from ops.query_ui import app

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
MAX = 500
RUN: dict[str, asyncio.Task[None] | list[Row]] = {}  # ponytail: one run at a time, one user
CSS = """:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2330;--dim:#5d6778;--line:#dde1e8;--go:#2457d6;--ok:#177245;--warn:#9a5b00;--bad:#b42318}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui}main{max-width:1000px;margin:auto;padding:20px 16px 60px}
nav a{margin-right:16px;color:var(--go)}h1{font-size:22px}h2{font-size:17px;margin:20px 0 6px}.c{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:10px 0;overflow-wrap:anywhere}
label{display:block;color:var(--dim);font-size:14px;margin-top:8px}input[type=text]{width:100%;font:inherit;padding:9px;border:1px solid var(--line);border-radius:6px}
button{font:inherit;padding:8px 14px;border-radius:6px;border:1px solid var(--go);background:var(--go);color:#fff;margin-top:10px;cursor:pointer}button.s{background:none;color:var(--go);margin:0;padding:3px 8px}
small,.d{color:var(--dim);font-size:14px}.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}b.big{font-size:18px}pre{white-space:pre-wrap;font:14px/1.45 system-ui;margin:4px 0}
.t{overflow-x:auto}table{border-collapse:collapse;width:100%}td,th{border-top:1px solid var(--line);padding:8px;text-align:left;vertical-align:top;font-size:14px}"""
GRADES = {"pass": "ok", "missing": "warn", "not found": "warn", "should say not found": "bad", "error": "bad"}  # fmt: skip
HELP = {"missing": "answered, but the expected fact is not in it: please read it",
        "not found": "no answer, though one was expected", "should say not found": "answered when it should not have"}  # fmt: skip


def shell(title: str, body: str, refresh: bool = False) -> str:
    again = "<meta http-equiv=refresh content=4>" if refresh else ""
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>{again}<title>{title}</title><style>{CSS}</style>"
            f"<main><nav><a href=/assistant>Assistant</a><a href=/ask>Quoted answer</a><a href=/tests>My tests</a><a href=/>Raw chunks and SQL</a></nav><h1>{title}</h1>{body}"
            f"<p class=d>Test tool, not the product. Model budget used: ${spent():.2f} of ${BUDGET_USD}.</p></main></html>")  # fmt: skip


def ask_form(q: str = "", expected: str = "", hidden: bool = True) -> str:
    return (f"<form method=post action=/ask class=c><label>Your question, in plain English<input type=text name=q required maxlength={MAX} value='{esc(q)}' placeholder='Will Travelers write a roofer in Texas on a BOP?'></label>"
            f"<label>Answer you expect (optional). Separate facts with ; or write: not found<input type=text name=expected maxlength={MAX} value='{esc(expected)}' placeholder='declined'></label>"
            f"<label><input type=checkbox name=hidden value=1{' checked' * hidden}> Also use guides that do not name their states (the live product hides these)</label><button>Ask</button></form>")  # fmt: skip


def claim_card(c: Checked) -> str:
    assert c.source is not None  # only kept claims reach here
    tone = "warn" if UNCONFIRMED in c.source.state_note else "ok"
    return (f"<div class=c><b class=big>{esc(c.claim.text)}</b><br><span class={tone}>{esc(c.source.state_note[:1].upper() + c.source.state_note[1:])}</span>"
            f"<br><small>{esc(c.source.carrier)}, {esc(c.source.where)}: “{esc(c.claim.quote)}”</small></div>")  # fmt: skip


def written_html(r: Result) -> str:
    """Everything the model wrote, kept or removed, word for word."""
    if not r.checked:
        why = "The model wrote nothing: it found no answer in the sources below." if r.sources else "The model was not asked: the search found no source."  # fmt: skip
        return f"<p>{why}</p>"
    rows = "".join(f"<tr><td>{esc(c.claim.text)}<td>{esc(c.claim.source)}<td>“{esc(c.claim.quote)}”<td>{'Code, from SQL' if c.by_code or c.claim.source.startswith('L') else 'Model'}<td class={'bad' if c.problem else 'ok'}>{esc('Removed: ' + c.problem if c.problem else 'Kept')}</tr>" for c in r.checked)  # fmt: skip
    return f"<div class='c t'><table><tr><th>Text<th>Source<th>Words quoted<th>Written by<th>Our check</tr>{rows}</table></div>"


def source_card(s: Source, r: Result) -> str:
    """One chunk in full, exactly as the model got it, with the first kept quote marked."""
    mine = [c for c in r.checked if c.claim.source == s.sid]
    kept = [c for c in mine if c.problem is None]
    use = "<b class=ok>used in the answer</b>" if kept else "<b class=bad>used, but removed</b>" if mine else "<span class=d>not used</span>"  # fmt: skip
    before, hit, after = split_at(s.text, (kept or mine)[0].claim.quote if mine else "")
    marked = f"<mark>{esc(hit)}</mark>" if hit else ""
    return f"<div class=c><b>{esc(s.sid)} {esc(s.carrier)}</b> {use}<br><small>{esc(s.where)} | {esc(s.state_note)}</small><pre>{esc(before)}{marked}{esc(after)}</pre></div>"


def result_html(r: Result, expected: str) -> str:
    """Pure. The checked answer, its grade, then how it was made."""
    a = r.asked
    said = [c.claim.text for c in r.kept]
    out = "<h2>Answer</h2>" + "".join(claim_card(c) for c in r.kept) if r.kept else "<h2>Answer</h2><div class=c><b class=big>Not found in the guides we have.</b></div>"  # fmt: skip
    if expected:
        g = grade(expected, said)
        out += f"<p>Against your expected answer (“{esc(expected)}”): <b class={GRADES[g]}>{g}</b> <small>{HELP.get(g, '')}</small></p>"
    understood = f"Carrier: {a.carrier or 'any'} | States: {', '.join(a.states) or 'the test agency’s 5 licensed states'} | Lines: {', '.join(a.lines) or 'any'} | Classes matched: {'; '.join(a.classes) or 'none'}"
    if a.wants_lines:
        understood += " | A list question: the answer is written from SQL, not by the model"
    if a.ignored:
        understood += f" | Not in our database: {', '.join(a.ignored)}"
    out += f"<h2>How it understood you</h2><p>{esc(understood)}</p>"
    out += f"<h2>Everything that was written, before our checks</h2>{written_html(r)}"
    secs = ", ".join(f"{k} {v / 1000:.1f}s" for k, v in r.ms.items())
    used = "".join(source_card(s, r) for s in r.sources)
    return (
        out
        + f"<p class=d>Time: {secs}. Cost: ${r.cost:.4f}.</p><h2>Context the model was given ({len(r.sources)})</h2><p class=d>V = verdict from SQL, L = lines of business counted in SQL, S = text chunk from search. Yellow = the words it quoted.</p>{used}"
    )


async def form_of(request: Request) -> dict[str, str]:
    """Same-page posts only: another web site must not be able to spend the budget or edit the tests."""
    if urlsplit(request.headers.get("origin", "")).netloc != request.headers.get("host"):
        raise HTTPException(403, "post from this page only")
    raw = parse_qs((await request.body())[:20_000].decode("utf-8", "replace"))
    return {k: v[0].strip()[:MAX] for k, v in raw.items()}


@app.get("/ask", response_class=HTMLResponse)
async def ask_page() -> str:
    return shell("Ask Aravali", ask_form())


@app.post("/ask", response_class=HTMLResponse)
async def ask(request: Request) -> str:
    f = await form_of(request)
    q, expected, hidden = f.get("q", ""), f.get("expected", ""), "hidden" in f
    form = ask_form(q, expected, hidden)
    if not q:
        return shell("Ask Aravali", form)
    try:
        async with httpx.AsyncClient(timeout=90) as http:
            r = await Lab(http).ask(q, hidden)
    except (GatewayError, BudgetError) as e:
        return shell("Ask Aravali", f"{form}<p class=bad>{esc(str(e))}</p>")
    save = (f"<form method=post action=/tests/add><input type=hidden name=q value='{esc(q)}'><input type=hidden name=expected value='{esc(expected)}'>"
            "<button class=s>Save to my tests</button></form>") if expected else "<p class=d>Fill in the expected answer to save this as a test.</p>"  # fmt: skip
    return shell("Ask Aravali", form + result_html(r, expected) + save)


def results_html(rows: list[Row]) -> str:
    if not rows:
        return "<p class=d>No run yet.</p>"
    heads = {"A": "A. Live state rule", "B": "B. With the hidden guides"}
    total = summary(rows)
    lines = "".join(f"<tr><td>{heads[m]}</td><td>{n['pass']} of {sum(n.values())}</td><td>{n['missing']}</td><td>{n['not found']}</td><td>{n['should say not found']}</td><td>{n['error']}</td></tr>" for m, n in total.items())  # fmt: skip
    by: dict[str, dict[str, Row]] = {}
    for r in rows:
        by.setdefault(r.question, {})[r.mode] = r
    body = "".join(f"<tr><td>{esc(q)}<br><small>Expected: {esc(next(iter(p.values())).expected)}</small></td>" + "".join(_cell(p.get(m)) for m in MODES) + "</tr>" for q, p in by.items())  # fmt: skip
    return (f"<div class='c t'><table><tr><th>Mode<th>Pass<th>Expected fact missing<th>No answer<th>Should say not found<th>Error</tr>{lines}</table></div>"
            f"<div class='c t'><table><tr><th>Question<th>{heads['A']}<th>{heads['B']}</tr>{body}</table></div>")  # fmt: skip


def _cell(r: Row | None) -> str:
    if r is None:
        return "<td>…</td>"
    said = "<br>".join(esc(t) for t in r.answer) or "Not found."
    removed = f"<br><small class=bad>Removed: {esc('; '.join(r.removed))}</small>" if r.removed else ""  # fmt: skip
    return f"<td><b class={GRADES[r.grade]}>{r.grade}</b><br>{said}{removed}<br><small>{r.seconds}s</small></td>"


@app.get("/tests", response_class=HTMLResponse)
async def tests_page() -> str:
    cases, task = load_cases(), RUN.get("task")
    busy = isinstance(task, asyncio.Task) and not task.done()
    rows = RUN.get("rows") if busy else latest()
    shown = list(rows) if isinstance(rows, list) else []
    failed = isinstance(task, asyncio.Task) and task.done() and not task.cancelled() and task.exception()  # fmt: skip
    top = f"<p>Running: {len(shown)} of {len(cases) * 2} answers done. This page updates itself.</p>" if busy else "<form method=post action=/tests/run><button>Run all my tests</button></form>"  # fmt: skip
    if failed:
        top += f"<p class=bad>The last run stopped: {esc(str(task.exception()))}</p>"  # type: ignore[union-attr]
    items = "".join(f"<tr><td>{esc(c.question)}<td>{esc(c.expected)}<td>{'not checked yet' if c.added_by == 'draft' else 'yours'}<td><form method=post action=/tests/remove><input type=hidden name=q value='{esc(c.question)}'><button class=s>Remove</button></form></tr>" for c in cases)  # fmt: skip
    add = (f"<form method=post action=/tests/add class=c><label>Question<input type=text name=q required maxlength={MAX}></label><label>Expected answer. Separate facts with ; or write: not found"
           f"<input type=text name=expected required maxlength={MAX}></label><button>Add test</button></form>")  # fmt: skip
    return shell("My tests", f"{top}{results_html(shown)}<h2>Add your own question and answer</h2>{add}<h2>All {len(cases)} tests</h2><div class='c t'><table><tr><th>Question<th>Expected<th>Checked by<th></tr>{items}</table></div>", busy)  # fmt: skip


@app.post("/tests/add")
async def tests_add(request: Request) -> RedirectResponse:
    f = await form_of(request)
    if f.get("q") and f.get("expected"):
        add_case(f["q"], f["expected"])
    return RedirectResponse("/tests", 303)


@app.post("/tests/remove")
async def tests_remove(request: Request) -> RedirectResponse:
    remove_case((await form_of(request)).get("q", ""))
    return RedirectResponse("/tests", 303)


@app.post("/tests/run")
async def tests_run(request: Request) -> RedirectResponse:
    await form_of(request)
    task = RUN.get("task")
    if not (isinstance(task, asyncio.Task) and not task.done()):
        rows: list[Row] = []

        async def go() -> None:
            async with httpx.AsyncClient(timeout=90) as http:
                await run_all(Lab(http), load_cases(), rows)

        RUN.update(rows=rows, task=asyncio.create_task(go()))
    return RedirectResponse("/tests", 303)
