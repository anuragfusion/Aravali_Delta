"""Read chosen pages of a GLOBAL source's current document again, logging the replies it replaces
(migration 0045, ADR 0051 addendum). A person chooses the pages, typically from
`python -m ops.batch_signals --list-empty`.

    uv run python -m ops.reread_pages --source SOURCE_ID --page N [--page M] --by NAME \
        --reason "TEXT" [--kind sections,legend,tables] [--dry-run]

--kind names the halves (default: sections,legend, read together as before; `tables` is ADR 0058's
third half, stored under its own version key, so it may be read alone). The halves are read with the live `extract` alias through
`read_missing`, with nothing stored given. Then, in ONE transaction, each half that read successfully
has its stored reply moved to reader_reply_discards (who, why, the reply whole) and the new reply is
stored. A half whose new read failed keeps its old reply. Prints the old and new counts side by side.

--dry-run shows what would be discarded and makes no model call and no write.
GLOBAL sources only; the service role runs it, never an agency path (invariant 1). --by and --reason
are required and must not be blank: without them it exits non-zero before touching the database.
"""

import argparse
import asyncio
import sys
from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from core.config.settings import DbRole, Settings, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.documents import fetch_latest_document
from core.db.repositories.reader_replies import (
    Discard,
    delete_reader_reply_logged,
    fetch_reader_halves,
    insert_reader_halves,
)
from core.db.repositories.sources import fetch_source
from core.enrichment.read_document import (
    KINDS,
    TABLES,
    ReadConfig,
    read_missing,
    read_missing_tables,
    versions_for,
)
from core.llm.client import LlmGateway
from core.models.ids import uuid7
from core.reader_run import read_config_for
from core.storage.s3 import S3Store
from ops.read_document import GLOBAL, load_document, make_sink

Halves = Mapping[tuple[int, str], Mapping[str, Any]]


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.reread_pages")
    p.add_argument("--source", type=UUID, required=True)
    p.add_argument("--page", type=int, action="append", required=True, help="repeat for more")
    p.add_argument("--by", required=True, help="your name: recorded with every discarded reply")
    p.add_argument("--reason", required=True, help="why these pages are read again")
    p.add_argument("--dry-run", action="store_true", help="show what would be discarded; no call")
    p.add_argument("--kind", default=",".join(KINDS), help="halves: sections,legend and/or tables")
    a = p.parse_args(argv)
    kinds = {k.strip() for k in a.kind.split(",") if k.strip()}
    if not kinds or kinds - {*KINDS, TABLES}:
        p.error(f"--kind is some of {', '.join((*KINDS, TABLES))}")
    if len(kinds & set(KINDS)) == 1:
        p.error("sections and legend are read together")
    a.kind = tuple(k for k in (*KINDS, TABLES) if k in kinds)
    if not a.by.strip() or not a.reason.strip():
        p.error("--by and --reason must not be blank")
    if min(a.page) < 1:
        p.error("--page starts at 1")
    a.page = sorted(set(a.page))
    return a


def config(settings: Settings, carrier: str | None, tables: bool = False) -> ReadConfig:
    """The ingest reader's config, from the one place it is built: same version, same attempts. A
    tables read is keyed as the ingest reader keys it once that half is on (ADR 0058)."""
    cfg = read_config_for(settings, GLOBAL, uuid7(), carrier)
    return replace(cfg, tables=True) if tables else cfg


def describe(half: Mapping[str, Any] | None, kind: str) -> str:
    if half is None:
        return "none stored"
    reading = half.get("reading")
    if reading is None:
        return f"unread ({half.get('failure')})"
    if kind == "legend":
        return f"{len(reading.get('legend', []))} legend entries"
    if kind == TABLES:
        tabs = reading.get("tables", [])
        return f"{len(tabs)} tables, {sum(len(t.get('rows', [])) for t in tabs)} rows"
    secs = reading.get("sections", [])
    return f"{len(secs)} sections, {sum(len(s.get('classes', [])) for s in secs)} classes"


def side_by_side(
    pages: list[int],
    old: Halves,
    new: Halves | None,
    failed: Mapping[tuple[int, str], str] = {},
    kinds: tuple[str, ...] = KINDS,
) -> list[str]:
    out = []
    for n in pages:
        for k in kinds:
            if new is None:
                after = "(dry run)"
            elif (n, k) in new:
                after = describe(new[(n, k)], k)
            else:
                why = failed.get((n, k))
                after = f"read failed{f' ({why})' if why else ''}; old reply kept"
            out.append(f"p{n} {k:<8} old: {describe(old.get((n, k)), k):<28} new: {after}")
    return out


async def _target(engine: AsyncEngine, a: argparse.Namespace) -> tuple[UUID, str] | str:
    """(document_id, raw_hash) of the source's current document, or why it is refused."""
    async with plain_session(engine) as s:
        source = await fetch_source(s, a.source)
        latest = await fetch_latest_document(s, a.source) if source else None
    if source is None or source.tenant_id != GLOBAL:
        return "refused: not a GLOBAL source"
    if latest is None:
        return "refused: the source has no current document"
    return latest.document_id, latest.raw_hash


async def _store(engine: AsyncEngine, a: argparse.Namespace, raw: str,
                 versions: Mapping[str, str], new: Halves) -> int:  # fmt: skip
    """One transaction: every successfully re-read half replaces its stored reply (under its kind's
    own version), logged."""
    moved = 0
    async with plain_session(engine) as s:
        for page, kind in new:
            moved += await delete_reader_reply_logged(
                s, Discard(raw, page, kind, versions[kind], a.by, a.reason)
            )
        await insert_reader_halves(s, raw, versions, new)
    return moved


async def run(a: argparse.Namespace, settings: Settings) -> int:
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        target = await _target(engine, a)
        if isinstance(target, str):
            print(target)
            return 1
        document_id, raw = target
        cfg = config(settings, None, TABLES in a.kind)  # the carrier is not in the version
        versions = {k: v for k, v in versions_for(cfg).items() if k in a.kind}
        async with plain_session(engine) as s:
            stored = await fetch_reader_halves(s, raw, versions)
        old = {key: v for key, v in stored.items() if key[0] in a.page}
        print(f"document {document_id} reader_version {versions}")
        if a.dry_run:
            print("\n".join(side_by_side(a.page, old, None, kinds=a.kind)))
            print(f"would discard {len(old)} stored halves; nothing called, nothing written")
            return 0
        return await _reread(engine, a, settings, (document_id, raw, versions), old)
    finally:
        await engine.dispose()


async def _reread(engine: AsyncEngine, a: argparse.Namespace, settings: Settings,
                  target: tuple[UUID, str, dict[str, str]], old: Halves) -> int:  # fmt: skip
    document_id, raw, versions = target
    # ponytail: load_document parses and renders every page; render only the named ones if it is slow
    loaded = await load_document(engine, S3Store(settings), settings, document_id)
    if isinstance(loaded, str):
        print(loaded)
        return 1
    absent = set(a.page) - {p.number for p in loaded.doc.pages}
    if absent:
        print(f"refused: no page {sorted(absent)} in this document; nothing read")
        return 1
    doc = replace(loaded.doc, pages=tuple(p for p in loaded.doc.pages if p.number in a.page))
    async with httpx.AsyncClient() as http:
        gw = LlmGateway(settings, http, make_sink(engine))
        new, failed = await read_kinds(gw, doc, loaded.pngs, config(settings, loaded.carrier,
                                       TABLES in a.kind), a.kind)  # fmt: skip
    moved = await _store(engine, a, raw, versions, new)
    print("\n".join(side_by_side(a.page, old, new, failed, a.kind)))
    want = len(a.page) * len(a.kind)
    print(f"discarded {moved}, stored {len(new)} of {want} halves")
    return 0 if len(new) == want else 2


async def read_kinds(gw: Any, doc: Any, pngs: Mapping[int, bytes] | None, cfg: ReadConfig,
                     kinds: tuple[str, ...]) -> tuple[dict[Any, Any], dict[tuple[int, str], str]]:  # fmt: skip
    """The named halves of every page with nothing stored given: (new halves, failures by half)."""
    new: dict[Any, Any] = {}
    failed: dict[tuple[int, str], str] = {}
    if KINDS[0] in kinds:
        pairs, new = await read_missing(gw, doc, pngs, cfg, {})
        failed = {(n, k): r.failure for n, pr in pairs.items()
                  for k, r in zip(KINDS, pr, strict=True) if r.failure}  # fmt: skip
    if TABLES in kinds:
        tabs, more = await read_missing_tables(gw, doc, pngs, cfg, {})
        new |= more
        failed |= {(n, TABLES): r.failure for n, r in tabs.items() if r.failure}
    return new, failed


def main() -> None:
    args = parse(sys.argv[1:])  # usage errors exit 2 here, before any connection
    sys.exit(asyncio.run(run(args, get_settings())))


if __name__ == "__main__":
    main()
