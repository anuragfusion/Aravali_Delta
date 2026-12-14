"""Read many stored documents with the two page readers; save every raw reading. Writes NO database
row except the spend records (the sink), so a prompt or derive change can be tried again for free.

    uv run python -m ops.read_documents_batch OUT (--silent | --ids FILE) --prompt sections-v3 \
        [--alias A] --budget USD [--resume] [--dry-run]

OUT/docs/<document_id>.json holds the saved readings per page (core.enrichment.read_document.save_pair);
OUT/summary.jsonl gets one line per document. --resume skips a document whose file exists and counts
its cost toward --budget. A refused document is a summary line and the run goes on.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from pathlib import Path
from uuid import UUID

import httpx

from core.chunking.sections_schema import PROMPTS
from core.chunking.vision import Extractor, reading_order_text
from core.config.settings import DbRole, Settings, TaskConfig, get_settings
from core.config.tasks import Task
from core.db import create_engine, plain_session
from core.db.repositories.documents import fetch_silent_documents
from core.enrichment.read_document import ReadConfig, derive, read_pages, save_pair
from core.enrichment.sections_rows import Context
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from core.storage.s3 import S3Store
from ops.bakeoff_pages import PageRef
from ops.bakeoff_run import estimate
from ops.model_bakeoff import FALLBACK_IN, FALLBACK_OUT
from ops.read_document import GLOBAL, Loaded, load_document, make_sink
from ops.read_documents_summary import summarise

Load = Callable[[UUID], Awaitable[Loaded | str]]


@dataclass(frozen=True)
class Env:
    gateway: Extractor
    load: Load
    seen: list[SpendRecord]  # every spend record the sink took, in order
    settings: Settings


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.read_documents_batch")
    p.add_argument("out", type=Path)
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument(
        "--silent", action="store_true", help="GLOBAL live documents with no live row"
    )
    which.add_argument("--ids", type=Path, help="file of document ids, one per line")
    p.add_argument("--prompt", choices=sorted(PROMPTS), required=True)
    p.add_argument("--alias", help="read with this extract alias instead of the configured one")
    p.add_argument(
        "--budget", type=Decimal, required=True, help="USD; stop once real spend reaches it"
    )
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="no model call: pages, calls, estimate")
    return p.parse_args(argv)


def check_fresh(a: argparse.Namespace) -> None:
    if (a.out / "summary.jsonl").exists() and not a.resume:
        raise SystemExit(
            f"{a.out / 'summary.jsonl'} exists: pass --resume (a fresh start pays again)"
        )


def _total(seen: list[SpendRecord]) -> Decimal:
    return sum((r.cost for r in seen), Decimal(0))


def _config(a: argparse.Namespace, loaded: Loaded, settings: Settings) -> ReadConfig:
    alias = a.alias or settings.task_models[Task.EXTRACT].alias
    return ReadConfig(
        CallScope(GLOBAL, str(uuid7())), alias, Context(loaded.carrier, ()),
        row_tol=settings.status_row_tol_points, concurrency=settings.reader_concurrency,
        wrap=settings.label_wrap, model_tag=a.alias or settings.reader_model_tag,
        sections_version=a.prompt,
    )  # fmt: skip


async def read_one(a: argparse.Namespace, i: UUID, env: Env) -> dict[str, object]:
    """Read one document; returns its summary line. Writes OUT/docs/<id>.json when it was read."""
    try:
        loaded = await env.load(i)
    except Exception as exc:  # a missing object or a parse failure refuses this one only
        loaded = f"refused: {type(exc).__name__}"
    if isinstance(loaded, str):
        return {"document_id": str(i), "refused": loaded}
    before, cfg = len(env.seen), _config(a, loaded, env.settings)
    pairs = await read_pages(env.gateway, loaded.doc, loaded.pngs, cfg)
    out = derive(loaded.doc, pairs, loaded.chunks, cfg)
    head = {"document_id": str(i), "carrier": loaded.carrier}
    saved = head | {
        "reader_version": out.reader_version, "alias": cfg.alias, "prompt": a.prompt,
        "parser_version": loaded.parser, "stored_parser_version": loaded.stored_parser,
        "pages": {str(n): save_pair(p) for n, p in pairs.items()},
        "counts": dict(out.counts), "unread_pages": list(out.unread_pages),
    }  # fmt: skip
    (a.out / "docs" / f"{i}.json").write_text(json.dumps(saved))
    return head | {
        "pages": len(loaded.doc.pages), "counts": dict(out.counts),
        "unread_pages": list(out.unread_pages), **summarise(out),
        "cost_usd": str(_total(env.seen[before:])),
    }  # fmt: skip


def _prior_cost(summary: Path) -> Decimal:
    if not summary.exists():
        return Decimal(0)
    lines = (json.loads(x) for x in summary.read_text().splitlines())
    return sum((Decimal(str(x.get("cost_usd", 0))) for x in lines), Decimal(0))


async def dry_run(ids: list[UUID], env: Env) -> None:
    refs: list[PageRef] = []
    refused = 0
    for i in ids:
        loaded = await env.load(i)
        if isinstance(loaded, str):
            refused += 1
            continue
        refs += [
            PageRef(loaded.carrier or "", str(i), "", p.number, len(reading_order_text(p)), p.width, p.height)
            for p in loaded.doc.pages
        ]  # fmt: skip
    low, high = estimate(refs, 2, ("text+image",))  # two reads per page
    print(f"documents: {len(ids) - refused}  refused: {refused}\npages: {len(refs)}")
    print(f"calls: {2 * len(refs)}")
    print(
        f"estimated ${low:.2f} to ${high:.2f} at the bake-off's worst-case rate "
        f"(${FALLBACK_IN}/${FALLBACK_OUT} per M tokens in/out): there is no price for the alias, "
        "so this is not its price"
    )


async def run(a: argparse.Namespace, ids: list[UUID], env: Env) -> int:
    if a.dry_run:
        await dry_run(ids, env)
        return 0
    check_fresh(a)
    (a.out / "docs").mkdir(parents=True, exist_ok=True)
    summary = a.out / "summary.jsonl"
    spent = _prior_cost(summary)
    for i in ids:
        if (a.out / "docs" / f"{i}.json").exists():
            continue
        if spent + _total(env.seen) >= a.budget:
            print(f"budget ${a.budget} reached at ${spent + _total(env.seen)}; stopping")
            return 0
        line = await read_one(a, i, env)
        with summary.open("a") as f:
            f.write(json.dumps(line) + "\n")
        print(f"{i} {line.get('refused') or 'read'} spent ${spent + _total(env.seen)}", flush=True)
    return 0


async def _ids(a: argparse.Namespace, settings: Settings) -> list[UUID]:
    if a.ids:
        rows = (x.strip() for x in a.ids.read_text().splitlines())
        return [UUID(x) for x in rows if x and not x.startswith("#")]
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        async with plain_session(engine) as s:
            return await fetch_silent_documents(s)
    finally:
        await engine.dispose()


async def _main(a: argparse.Namespace, settings: Settings) -> int:
    if a.alias:  # one task, one alias (as ops.read_document does)
        tm = {**settings.task_models, Task.EXTRACT: TaskConfig(alias=a.alias)}
        settings = settings.model_copy(update={"task_models": tm})
    ids = await _ids(a, settings)
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    seen: list[SpendRecord] = []
    try:
        async with httpx.AsyncClient() as http:
            gw = LlmGateway(settings, http, make_sink(engine, seen))
            load = partial(load_document, engine, S3Store(settings), settings)
            return await run(a, ids, Env(gw, load, seen, settings))
    finally:
        print(f"spend_rows: {len(seen)}\ncost_usd: {_total(seen)}")
        await engine.dispose()


def main() -> None:
    try:
        code = asyncio.run(_main(parse(sys.argv[1:]), get_settings()))
    except Exception as exc:  # usage or environment: one line, exit 1
        print(f"error: {type(exc).__name__}")
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
