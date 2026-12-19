"""Dev page: ask the DEV corpus a question and see which part came from SQL and which from text search.

Served with the answer lab: see ops/answer_ui.py for the command.

Read only, this machine only, no login: never deploy it. Column 3 drops the state filter to show what
the live product hides (invariant 2); those chunks are for debugging, never an answer for a producer."""

import secrets
from html import escape as esc
from typing import Annotated
from uuid import uuid4

import httpx
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
from pydantic import SecretStr
from sqlalchemy import event

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.reference import fetch_lob_names
from core.db.repositories.registry import fetch_carrier_ids
from core.models.context import TenantContext
from core.models.search import JURISDICTION_BLIND_MODES, Filters, Hit, SearchRequest
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from core.retrieve_all import Resolved, RetrieveRequest, retrieve_resolved
from core.review import build_embedder

CTX = TenantContext("agy_probe")  # the dev agency licensed in CA, FL, OH, TX, WA
S = get_settings().model_copy(update={"cache_token_secret": SecretStr(secrets.token_hex(32))})
API, SVC = create_engine(S, DbRole.API), create_engine(S, DbRole.SERVICE)
# ponytail: one shared list, so two questions at once mix their SQL; fine for one user
LOG: list[str] = []
app = FastAPI()
CSS = "body{font:14px system-ui;margin:20px;color:#1c2330}form *{font:inherit;margin:2px;padding:6px}.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}.c{border:1px solid #ccd;border-radius:8px;padding:8px;margin:8px 0;white-space:pre-wrap;overflow-wrap:anywhere}.bad{background:#fff1ee}small{color:#566}"


@event.listens_for(API.sync_engine, "before_cursor_execute")
def _log(_c: object, _cur: object, sql: str, params: object, *_: object) -> None:
    LOG.append(f"{' '.join(sql.split())}\n-- {str(params)[:300]}")


def chunks(hits: tuple[Hit, ...], names: dict[str, str]) -> str:
    """Pure. One card per chunk: carrier, page, state scope, the rank each search arm gave it, text."""
    return "".join(
        f"<div class='c{' bad' if h.jurisdiction_mode in JURISDICTION_BLIND_MODES else ''}'><b>{esc(names.get(str(h.carrier_id), '?'))}</b> p{h.page_start}"
        f" <small>state: {esc(h.jurisdiction_mode or '?')} {esc(', '.join(h.jurisdictions[:6]))} | meaning rank {h.dense_rank or '-'} | keyword rank {h.lexical_rank or '-'}</small>\n{esc(h.text[:900])}</div>"
        for h in hits
    ) or "<p>Nothing returned.</p>"  # fmt: skip


def verdicts(r: Resolved, names: dict[str, str]) -> str:
    """Pure. The SQL half: one card per line, state and carrier, with its conditions and source text."""
    out = [f"<p>Not asked: {esc(r.resolution.skipped)}</p>"] if r.resolution.skipped else []
    for lob, m in r.resolution.by_lob.items():
        for x in m.results:
            w, f = x.fact.winner, x.fact
            ev = r.evidence.get(w.statement_id) if w else None
            src = f"p{ev.hit.page_start}: {ev.hit.text[:400]}" if ev and ev.hit else "no source"
            notes = "".join(f"\nNote: {c.text}" for c in f.conditions + f.unresolved_notes)
            out.append(f"<div class='c'><b>{esc(f'{names.get(x.carrier_id)} | {lob} | {x.jurisdiction} | {w.value if w else f.state}')}</b>"
                       f"\nstate: {esc(f.jurisdiction_status or '-')}{esc(notes)}\n<small>{esc(src)}</small></div>")  # fmt: skip
    return "".join(out) or "<p>No matching appetite row.</p>"


def select(name: str, options: dict[str, str], chosen: str) -> str:
    opts = "".join(f"<option value='{esc(k)}'{' selected' * (k == chosen)}>{esc(v)}</option>" for k, v in options.items())  # fmt: skip
    return f"<select name='{name}'><option value=''>any {name}</option>{opts}</select>"


Text = Annotated[str, Query(max_length=500)]


@app.get("/", response_class=HTMLResponse)
async def page(q: Text = "", carrier: Text = "", line: Text = "", state: Text = "", cls: Text = "") -> str:  # fmt: skip
    async with plain_session(SVC) as ses:
        ids = {n: i for n, i in (await fetch_carrier_ids(ses, "US")).items()}
        lobs = await fetch_lob_names(ses)
    names: dict[str, str] = {}
    for n, group in ids.items():  # the name comes before its aliases: keep the first
        for i in group:
            names.setdefault(str(i), n)
    form = (f"<form><input name=q size=60 placeholder='Question' value='{esc(q)}'>{select('carrier', {n: n for n in sorted(names.values())}, carrier)}{select('line', lobs, line)}"
            f"<input name=state size=6 placeholder=US-TX value='{esc(state)}'><input name=cls size=30 placeholder='Business class, as the guide prints it' value='{esc(cls)}'><button>Ask</button></form>")  # fmt: skip
    head = f"<!doctype html><meta charset=utf-8><title>Aravali query</title><style>{CSS}</style><p><a href=/ask>Ask and answer</a> | <a href=/tests>My tests</a></p><h2>Aravali retrieval inspector (dev)</h2>{form}"
    if not q.strip():
        return head
    LOG.clear()
    who = tuple(ids.get(carrier, ()))
    async with httpx.AsyncClient(timeout=60) as http:
        deps = RetrievalDeps(API, build_embedder(API, S, http).gateway, S)
        try:
            req = RetrieveRequest(q, (state.strip().upper(),) if state.strip() else (), who, (line,) if line else (), cls.strip() or None)  # fmt: skip
            live = await retrieve_resolved(deps, CTX, req, str(uuid4()))
        except ValueError as e:
            return f"{head}<p>{esc(str(e))}</p>"
        sql = "".join(f"<div class='c'>{esc(s)}</div>" for s in LOG)
        free = await retrieve(deps, CTX, SearchRequest(q, Filters((), who), 8), str(uuid4()))
    return (f"{head}<div class=g><div><h3>1. Verdict: SQL rows, then rules</h3>{verdicts(live.resolved, names)}</div>"
            f"<div><h3>2. Text search: what the product returns</h3>{chunks(live.result.hits, names)}</div>"
            f"<div><h3>3. Same search, state filter off</h3><p>Red = hidden from the product: no confirmed state.</p>{chunks(free.hits, names)}</div></div>"
            f"<details><summary>SQL that ran for 1 and 2 ({len(LOG)} logged in all)</summary>{sql}</details>")  # fmt: skip
