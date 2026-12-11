"""The review pack (parser plan, Phase 0): for each document the dry run says would change, the rendered
pages beside the chunks before (the live ledger) and after (this checkout), so a person can judge a
chunker change by eye.

    uv run python -m ops.review_pack --dry-run DIR --out DIR [--also TEXT ...] [--dpi 100]

`--also TEXT` adds the documents whose URL contains TEXT even when nothing changed, and shows their
current reading page by page. Read-only: nothing is written to the database or the store and no model
is called. Chunks already pending absence (an earlier re-baseline's leftovers) are counted, not shown.
Writes one self-contained HTML file per document and index.html into DIR.
"""

import argparse
import asyncio
import json
import re
import sys
from base64 import b64encode
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any
from uuid import UUID

import core.ingest as ingest_mod
from core.chunking.parse import render_pages
from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.jobs import fetch_chunk_refs
from core.db.repositories.ledger import fetch_live_chunks
from core.db.repositories.re_enrich import fetch_enrichment_forms
from core.hashing.delta import diff_chunks
from core.models.ingest import Delta, IncomingChunk
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store
from ops.dry_rebaseline import tally
from ops.reading_report import Target, carrier_names, file_name, targets

FULL = 100_000  # characters of an old chunk's text: all of it
SHOWN = ("new", "replaced", "absent_new", "absent_pending", "quarantined")
_CSS = """body{font:14px/1.5 system-ui,sans-serif;margin:24px;color:#1b2430;background:#fff}
section{border-top:1px solid #ccd5dd;margin-top:20px;padding-top:12px}
.grid{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr) minmax(0,1fr);gap:16px}
img{max-width:100%;border:1px solid #ccd5dd}.muted{color:#56646f}
.chunk{border-left:4px solid #aab4bd;padding:4px 8px;margin:0 0 10px}
.new{border-color:#2e8b57}.removed{border-color:#c0392b}.replaced{border-color:#d68910}
.path{font-weight:600}pre{white-space:pre-wrap;margin:4px 0 0;font:13px/1.45 ui-monospace,monospace}
table{border-collapse:collapse}td,th{border-bottom:1px solid #ccd5dd;padding:4px 10px;text-align:left}"""


@dataclass(frozen=True)
class Side:
    path: str
    text: str
    change: str  # new | removed | replaced | current


@dataclass(frozen=True)
class PageView:
    page: int | None
    before: list[Side]
    after: list[Side]


@dataclass(frozen=True)
class Deps:
    engine: AsyncEngine
    store: ObjectStore
    settings: Settings
    dpi: int


def changed(run: Mapping[str, Any]) -> bool:
    return bool(run["new"] or run["replaced"] or run["absent_new"])


def _side(c: IncomingChunk, change: str) -> Side:
    return Side(c.display_path, c.text, change)


def _old(chunk_id: UUID, old_text: Mapping[UUID, tuple[str, str]], change: str) -> Side:
    path, text = old_text.get(chunk_id, ("(not found in the ledger)", ""))
    return Side(path, text, change)


def group_by_page(
    delta: Delta,
    old_text: Mapping[UUID, tuple[str, str]],
    old_page: Mapping[UUID, int | None],
    current: bool,
) -> list[PageView]:
    """Changed chunks by page: the old side under the page it was cited to, the new under its own.
    `current` adds every unchanged chunk too (a document shown for its reading, not a change)."""
    before: dict[int | None, list[Side]] = defaultdict(list)
    after: dict[int | None, list[Side]] = defaultdict(list)
    for c in delta.to_embed:
        if not c.is_quarantined:  # read again as an unreadable table: never live, not a change
            after[c.page_start].append(_side(c, "new"))
    for was, now in delta.replaced:
        page = old_page.get(was.chunk_id, now.page_start)
        before[page].append(_old(was.chunk_id, old_text, "replaced"))
        after[now.page_start].append(_side(now, "replaced"))
    for was in delta.absent:
        if not was.pending_retire_count:
            before[old_page.get(was.chunk_id)].append(_old(was.chunk_id, old_text, "removed"))
    if current:
        for _, now in delta.to_touch:
            if not now.is_quarantined:
                after[now.page_start].append(_side(now, "current"))
    pages = sorted(before.keys() | after.keys(), key=lambda p: (p is None, p or 0))
    return [PageView(p, before.get(p, []), after.get(p, [])) for p in pages]


def _sides(sides: Sequence[Side]) -> str:
    return (
        "".join(
            f'<div class="chunk {s.change}"><div class="path">{s.change}: {escape(s.path)}</div>'
            f"<pre>{escape(s.text)}</pre></div>"
            for s in sides
        )
        or '<p class="muted">(none)</p>'
    )


def document_html(
    title: str, counts: Mapping[str, int], pages: Sequence[PageView], images: Mapping[int, bytes]
) -> str:
    line = " · ".join(f"{k} {counts[k]}" for k in SHOWN if k in counts)
    parts = [
        f'<!doctype html><meta charset="utf-8"><title>{escape(title)}</title><style>{_CSS}</style>',
        f'<h1>{escape(title)}</h1><p class="muted">{escape(line)}</p>',
    ]
    if not pages:
        parts.append("<p>No change to show.</p>")
    for v in pages:
        png = images.get(v.page) if v.page is not None else None
        pic = (
            f'<img alt="page {v.page}" src="data:image/png;base64,{b64encode(png).decode()}">'
            if png
            else '<p class="muted">Page not rendered.</p>'
        )
        parts.append(
            f"<section><h2>Page {v.page if v.page is not None else 'unknown'}</h2>"
            f'<div class="grid"><div>{pic}</div><div><h3>Before (live ledger)</h3>'
            f"{_sides(v.before)}</div><div><h3>After (this checkout)</h3>{_sides(v.after)}</div>"
            "</div></section>"
        )
    return "\n".join(parts)


def index_html(entries: Sequence[tuple[str, str, Mapping[str, int]]]) -> str:
    head = "".join(f"<th>{k}</th>" for k in SHOWN)
    rows = "".join(
        f'<tr><td><a href="{escape(name)}">{escape(title)}</a></td>'
        + "".join(f"<td>{counts.get(k, 0)}</td>" for k in SHOWN)
        + "</tr>"
        for name, title, counts in entries
    )
    return (
        f'<!doctype html><meta charset="utf-8"><title>Review pack</title><style>{_CSS}</style>'
        f'<h1>Review pack</h1><p class="muted">{len(entries)} documents</p>'
        f"<table><tr><th>document</th>{head}</tr>{rows}</table>"
    )


async def build_document(d: Deps, t: Target, current: bool) -> tuple[str, dict[str, int]]:
    async with plain_session(d.engine) as s:
        live = await fetch_live_chunks(s, t.source.source_id)
    data = await d.store.get(t.source.tenant_id, t.object_key)
    authority = ingest_mod.authority_for(t.source.tenant_id, t.source.source_type)
    _, _, chunks = await ingest_mod.derive_chunks(d.settings, data, authority)
    delta = diff_chunks(live, chunks)
    fresh = [o.chunk_id for o in delta.absent if not o.pending_retire_count]
    ids = fresh + [o.chunk_id for o, _ in delta.replaced]
    async with plain_session(d.engine) as s:
        refs = await fetch_chunk_refs(s, ids, FULL) if ids else {}
        forms = await fetch_enrichment_forms(s, ids) if ids else {}
    old_text = {k: (display, body) for k, (_, display, body) in refs.items()}
    old_page = {k: f.get("page") for k, f in forms.items()}
    pages = group_by_page(delta, old_text, old_page, current)
    wanted = [p.page for p in pages if p.page is not None]
    images = await asyncio.to_thread(render_pages, data, wanted, d.dpi)
    counts = tally(delta)
    return document_html(f"{t.carrier} · {file_name(t.url)}", counts, pages, images), counts


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pages beside their chunks, before and after.")
    p.add_argument("--dry-run", type=Path, required=True, help="a dry_rebaseline output directory")
    p.add_argument("--out", type=Path, required=True, help="directory for the pack")
    p.add_argument("--also", action="append", default=[], help="add documents whose URL has TEXT")
    p.add_argument("--dpi", type=int, default=100)
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    runs = json.loads((args.dry_run / "dry_run.json").read_text())
    wanted = {r["source_id"] for r in runs if changed(r)}
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE)
    found, _ = await targets(engine, await carrier_names(engine, None), "")
    picked = [(t, False) for t in found if str(t.source.source_id) in wanted]
    picked += [
        (t, True)
        for t in found
        if str(t.source.source_id) not in wanted and any(a in t.url for a in args.also)
    ]
    deps = Deps(engine, S3Store(settings), settings, args.dpi)
    args.out.mkdir(parents=True, exist_ok=True)
    entries = []
    for t, current in picked:
        html, counts = await build_document(deps, t, current)
        title = f"{t.carrier} · {file_name(t.url)}"
        name = (
            re.sub(r"[^A-Za-z0-9._-]+", "_", title)[:120] + f"__{str(t.source.source_id)[:8]}.html"
        )
        (args.out / name).write_text(html)
        entries.append((name, title, counts))
    (args.out / "index.html").write_text(index_html(entries))
    await engine.dispose()
    print(
        f"{len(entries)} documents ({len(wanted)} changed by the dry run); open {args.out / 'index.html'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
