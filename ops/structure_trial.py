"""PROTOTYPE, paid (combined reading trial, plan 2026-12-13): read GLOBAL carrier PDFs with a model that POINTS
at LiteParse's runs. Bedrock through the LiteLLM gateway; carrier documents only, never a tenant's
(invariant 16). Nothing is written to any database: readings are saved as JSON files.

Per document: an outline pass (text only, run by the reader named with --outline-reader), then one call
per page with 20 or more words (page image + numbered runs + the outline's context). A saved reading is
never paid for twice: files are keyed by source, page, reader alias and prompt version. Every call's cost
goes into <out>/costs.jsonl, and no call starts once the total there reaches --budget.

    uv run python -m ops.structure_trial --reader bakeoff-kimi-k2-5 --out DIR --budget 20 \\
        [--outline-reader bakeoff-kimi-k2-5] [--only FILE:PAGE,...] [--limit-pages N]
"""

import argparse
import asyncio
import json
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from core.chunking.parse import parse_pdf, render_pages
from core.config.settings import DbRole, Settings, TaskConfig, get_settings
from core.config.tasks import Task
from core.db import create_engine
from core.llm.client import LlmGateway
from core.llm.errors import OffSchemaError
from core.models.context import CallScope
from core.models.ids import uuid7
from core.parsing.outline import build_outline, heading_texts, page_context, render_outline_input
from core.parsing.page_index import PageIndex, index_page, render_index
from core.parsing.structure_schema import (
    OUTLINE_SYSTEM,
    OUTLINE_VERSION,
    PAGE_SYSTEM,
    PROMPT_VERSION,
    OutlineReading,
    PageStructure,
)
from core.storage.s3 import S3Store
from ops.reading_report import Target, carrier_names, targets
from ops.vision_probe import DPI

MIN_WORDS = 20
MAX_PX = 2000  # longest side of a page image; a slide-sized page at DPI was refused by the provider
ASK = "Map the structure of the attached page. Outline context, then the page's runs:"


@dataclass(frozen=True)
class Job:
    target: Target
    index: PageIndex
    png: bytes
    context: str
    out: Path


class Ledger:
    """Costs of every call so far, in a file, so a stopped run resumes under the same budget."""

    def __init__(self, path: Path, budget: Decimal) -> None:
        self.path, self.budget = path, budget
        lines = path.read_text().splitlines() if path.exists() else []
        self.spent = sum((Decimal(json.loads(x)["cost"]) for x in lines), Decimal(0))

    async def sink(self, record: Any) -> None:
        self.spent += record.cost
        with self.path.open("a") as f:
            f.write(json.dumps({"cost": str(record.cost), "at": time.time()}) + "\n")

    def over(self) -> bool:
        return self.spent >= self.budget


def _settings(alias: str) -> Settings:
    s = get_settings()
    models = {**s.task_models, Task.EXTRACT: TaskConfig(alias=alias)}
    return s.model_copy(update={"task_models": models, "llm_timeout_seconds": 240.0})


def _only(spec: str | None) -> list[tuple[str, int]] | None:
    if not spec:
        return None
    return [(f.strip(), int(p)) for f, _, p in (x.rpartition(":") for x in spec.split(","))]


def _wanted(
    t: Target,
    page: int,
    only: list[tuple[str, int]] | None,
    skip: list[tuple[str, int]] | None = None,
) -> bool:
    picked = only is None or any(f in t.url and p == page for f, p in only)
    return picked and not any(f in t.url and p == page for f, p in skip or [])


def _dpi(page: PageIndex) -> int:
    """DPI, lowered for a page so large that its image would pass MAX_PX on its longer side."""
    return min(DPI, int(MAX_PX * 72 / max(page.width, page.height)))


def _render(data: bytes, pages: list[PageIndex]) -> dict[int, bytes]:
    out: dict[int, bytes] = {}
    for dpi in sorted({_dpi(p) for p in pages}):
        out.update(render_pages(data, [p.page for p in pages if _dpi(p) == dpi], dpi=dpi))
    return out


async def _outline(
    gw: LlmGateway, t: Target, pages: list[PageIndex], out: Path
) -> OutlineReading | None:
    path = out / f"outline_{OUTLINE_VERSION}" / f"{t.source.source_id}.json"
    if path.exists():
        return OutlineReading.model_validate(json.loads(path.read_text())["reading"])
    scope = CallScope("GLOBAL", str(uuid7()))
    try:
        read = await gw.llm_extract_page(
            OUTLINE_SYSTEM, render_outline_input(pages), OutlineReading, scope
        )
    except Exception as exc:  # a failed outline: the pages are read without one
        print(f"  outline failed {t.url[-50:]}: {type(exc).__name__}", flush=True)
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"source_id": str(t.source.source_id), "url": t.url,
                                "prompt": PROMPT_VERSION, "reading": read.model_dump()}))  # fmt: skip
    return read


async def _jobs(
    args: argparse.Namespace,
    gw_outline: LlmGateway | None,
    store: S3Store,
    found: list[Target],
    ledger: Ledger,
) -> list[Job]:
    only, skip, jobs = _only(args.only), _only(args.skip), []
    reader_dir = args.out / f"{args.reader}_{PROMPT_VERSION}{args.tag}"
    for t in found:
        data = await store.get(t.source.tenant_id, t.object_key)
        if not data.startswith(b"%PDF"):
            continue
        doc = parse_pdf(data)
        pages = [index_page(p) for p in doc.pages]
        want = [p for p in pages if len(p.runs) >= MIN_WORDS and _wanted(t, p.page, only, skip)]
        if not want:
            continue
        read = (
            await _outline(gw_outline, t, pages, args.out)
            if gw_outline and not ledger.over()
            else None
        )
        outline = build_outline(pages, read or OutlineReading())
        texts = heading_texts(outline, pages)
        pngs = _render(data, want)
        for p in want:
            out = reader_dir / f"{t.source.source_id}_p{p.page}.json"
            if not out.exists():
                jobs.append(Job(t, p, pngs[p.page], page_context(outline, p, texts), out))
    return jobs[: args.limit_pages] if args.limit_pages else jobs


async def _read(gw: LlmGateway, job: Job, ledger: Ledger, failed: list[str]) -> None:
    if ledger.over():
        return
    data = f"{ASK}\n{job.context}\n\n{render_index(job.index)}"
    try:
        try:
            read = await gw.llm_extract_page(
                PAGE_SYSTEM, data, PageStructure, CallScope("GLOBAL", str(uuid7())), (job.png,)
            )
        except OffSchemaError:  # one more try: a reply that is not the shape is never repaired
            read = await gw.llm_extract_page(
                PAGE_SYSTEM, data, PageStructure, CallScope("GLOBAL", str(uuid7())), (job.png,)
            )
    except Exception as exc:
        cause = str(exc.__cause__ or "").replace("\n", " ")[:300]
        failed.append(f"{job.target.url[-50:]} p{job.index.page}: {type(exc).__name__} {cause}")
        return
    job.out.parent.mkdir(parents=True, exist_ok=True)
    job.out.write_text(json.dumps({"source_id": str(job.target.source.source_id), "url": job.target.url,
                                   "page": job.index.page, "prompt": PROMPT_VERSION, "reading": read.model_dump()}))  # fmt: skip


async def main(args: argparse.Namespace) -> None:
    args.out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(args.out / "costs.jsonl", Decimal(str(args.budget)))
    base = get_settings()
    eng = create_engine(base, DbRole.SERVICE)
    found, _ = await targets(eng, await carrier_names(eng, None), "")
    await eng.dispose()
    store, t0, failed = S3Store(base), time.time(), []
    async with httpx.AsyncClient(timeout=300) as http:
        gw = LlmGateway(_settings(args.reader), http, ledger.sink)
        gw_outline = (
            LlmGateway(_settings(args.outline_reader), http, ledger.sink)
            if args.outline_reader
            else None
        )
        jobs = await _jobs(args, gw_outline, store, found, ledger)
        print(f"{len(jobs)} page calls to make; ${ledger.spent:.3f} spent so far", flush=True)
        sem, done = asyncio.Semaphore(args.parallel), [0]

        async def one(job: Job) -> None:
            async with sem:
                await _read(gw, job, ledger, failed)
                done[0] += 1
                if done[0] % 10 == 0:
                    print(
                        f"  {done[0]}/{len(jobs)}, ${ledger.spent:.3f}, {time.time() - t0:.0f}s, {len(failed)} failed",
                        flush=True,
                    )

        await asyncio.gather(*(one(j) for j in jobs))
    print(f"done: {done[0]} pages, {len(failed)} failed, ${ledger.spent:.4f} spent in total")
    for f in failed[:30]:
        print("  failed:", f)
    if ledger.over():
        print("STOPPED AT BUDGET")


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reader", required=True)
    p.add_argument("--outline-reader")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--budget", type=float, required=True)
    p.add_argument("--only")
    p.add_argument("--limit-pages", type=int)
    p.add_argument("--skip", help="FILE:PAGE,... pages not to read (the rule reader's grid pages)")
    p.add_argument("--parallel", type=int, default=4)
    p.add_argument(
        "--tag", default="", help="a suffix for a second, independent read by the same model"
    )
    return p.parse_args()


if __name__ == "__main__":
    asyncio.run(main(_args()))
