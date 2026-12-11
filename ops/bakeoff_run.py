"""The reader bake-off over the whole corpus (owner ruling 2026-12-09). Dev only, needs `make dev`.

    uv run python -m ops.bakeoff_run CORPUS OUT --pages 40 --must NV.pdf:2 --budget 8 --dry-run
    uv run python -m ops.bakeoff_run CORPUS OUT --pages 40 --must NV.pdf:2 --budget 8
    uv run python -m ops.bakeoff_run CORPUS OUT --pages 40 --must NV.pdf:2 --budget 8 --resume

CORPUS is made by `ops.export_corpus`. Models are the `bakeoff-*` aliases of ops/litellm/config.yaml:
no model name is in code. Every call is appended to OUT/calls.jsonl as it finishes, so a dropped
connection loses one call, and `--resume` pays for none twice (the budget counts the whole file).
A run refuses an existing calls.jsonl without `--resume`: starting again by accident is paid for.
What it counts is in core/chunking/reader_score.py; nothing here is a score or a ranking."""

import argparse
import asyncio
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from core.chunking.parse import parse_pdf, render_pages
from core.chunking.reader_score import PageScore, score_page
from core.chunking.vision import read_page, reading_order_text
from core.chunking.vision_schema import PROMPT_VERSION, PageReading
from core.config.settings import Settings, TaskConfig, get_settings
from core.config.tasks import Task
from core.llm.client import LlmGateway
from core.models.blocks import Page
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from ops import bakeoff_sections
from ops.bakeoff_pages import PageRef, call_key, load_done, load_manifest, sample_pages
from ops.model_bakeoff import FALLBACK_IN, FALLBACK_OUT, _charge, aliases, model_info
from ops.vision_probe import DPI, _load_dev_env

VARIANTS = ("image", "text+image")
TEXT_ONLY = "text"  # no image: the only variant a model that cannot see runs
_SYSTEM_TOKENS = 526  # the prompt, about 476 tokens, and the ask


def estimate(
    refs: list[PageRef], models: int, variants: tuple[str, ...]
) -> tuple[Decimal, Decimal]:
    """(low, high) dollars at the bake-off's own worst-case rate. Image tokens are w*h/750 (an
    estimate; each provider counts its own way); output is between a quarter of the page's text and
    all of it. Rates are the fallback charge, not any model's price list."""
    low = high = Decimal(0)
    for r in refs:
        image = int(r.w * DPI / 72) * int(r.h * DPI / 72) // 750
        text = r.chars // 4
        for v in variants:
            seen = 0 if v == TEXT_ONLY else image
            tokens_in = seen + _SYSTEM_TOKENS + (text if v != "image" else 0)
            low += Decimal(tokens_in) * FALLBACK_IN + Decimal(text // 4) * FALLBACK_OUT
            high += Decimal(tokens_in) * FALLBACK_IN + Decimal(text) * FALLBACK_OUT
    scale = Decimal(models) / 1_000_000
    return low * scale, high * scale


def variants_for(model: str, requested: tuple[str, ...], text_only: set[str]) -> tuple[str, ...]:
    """A model that cannot see runs only the text variant; one that can never runs it."""
    if model in text_only:
        return (TEXT_ONLY,)
    return tuple(v for v in requested if v != TEXT_ONLY)


def model_settings(base: Settings, model: str, caps: dict[str, int]) -> Settings:
    """This model's own output limit when its provider's is below the default."""
    cap = min(caps.get(model, base.vision_max_tokens), base.vision_max_tokens)
    return base.model_copy(update={"vision_max_tokens": cap})


async def read_and_score(
    gw: Any, png: bytes, page: Page, variant: str, scope: CallScope
) -> tuple[PageReading, PageScore]:
    text = reading_order_text(page) if variant != "image" else None
    reading = await read_page(gw, None if variant == TEXT_ONLY else png, scope, text)
    return reading, score_page(reading, page)


def record(base: dict[str, Any], reading: PageReading | None, score: PageScore | None,
           rec: SpendRecord | None, error: str | None) -> dict[str, Any]:  # fmt: skip
    """One line of calls.jsonl. A failed call is a result with `ok` false, never a crash or a zero."""
    from core.chunking.reader_score import named_labels

    out = base | {"ok": error is None, "error": error,
                  "prompt_tokens": rec.prompt_tokens if rec else 0,
                  "completion_tokens": rec.completion_tokens if rec else 0,
                  "cost_usd": float(_charge(rec))}  # fmt: skip
    if reading is not None and score is not None:
        out |= {"named": score.named, "verified": score.verified, "spacing_only": score.spacing_only, "empty": score.empty, "condition_items": score.conditions,
                "uncertain": score.uncertain, "labels": named_labels(reading),
                "verified_labels": list(score.verified_labels),
                "uncertain_text": reading.uncertain,
                "reading": reading.model_dump()}  # fmt: skip
    return out


async def one(
    model: str, variant: str, ref: PageRef, repeat: int, ctx: dict[str, Any]
) -> dict[str, Any]:
    spend: dict[str, SpendRecord] = {}

    async def sink(r: SpendRecord) -> None:
        spend[str(r.trace_id)] = r

    settings = model_settings(ctx["settings"], model, ctx["caps"]).model_copy(update={"task_models": {
        **ctx["settings"].task_models, Task.EXTRACT: TaskConfig(alias=model)}})  # fmt: skip
    scope = CallScope("GLOBAL", str(uuid7()))
    base = {"model": model, "variant": variant, "prompt_version": PROMPT_VERSION,
            "carrier": ref.carrier, "file": ref.file, "sha": ref.sha, "page": ref.page,
            "repeat": repeat}  # fmt: skip
    t0 = time.monotonic()
    png, page = ctx["png"][(ref.sha, ref.page)], ctx["page"][(ref.sha, ref.page)]
    try:
        async with ctx["sem"]:
            gw = LlmGateway(settings, ctx["http"], sink)
            reading, score = await read_and_score(gw, png, page, variant, scope)
        err = None
    except Exception as exc:  # a failed call is a result, not a crash
        reading = score = None
        err = f"{type(exc).__name__}: {str(exc)[:80]} {getattr(exc, 'detail', '') or ''}"[:240]
    rec = spend.get(scope.trace_id)
    ctx["spent"] += _charge(rec)
    return record(base | {"seconds": round(time.monotonic() - t0, 1)}, reading, score, rec, err)


def prepare(corpus: Path, refs: list[PageRef]) -> dict[str, Any]:
    ctx: dict[str, Any] = {"png": {}, "page": {}}
    pdfs = {r.sha: (corpus / f"{r.sha}.pdf").read_bytes() for r in refs}
    for r in refs:
        ctx["png"][(r.sha, r.page)] = render_pages(pdfs[r.sha], [r.page], dpi=DPI)[r.page]
        ctx["page"][(r.sha, r.page)] = parse_pdf(pdfs[r.sha], target_pages=str(r.page)).pages[0]
    return ctx


def estimate_plan(refs: list[PageRef], plan: dict[str, tuple[str, ...]]) -> tuple[Decimal, Decimal]:
    """The dry-run estimate over what each model will actually run."""
    low = high = Decimal(0)
    for v in {v for vs in plan.values() for v in vs}:
        lo, hi = estimate(refs, sum(v in vs for vs in plan.values()), (v,))
        low, high = low + lo, high + hi
    return low, high


async def main_async(a: argparse.Namespace) -> None:
    refs = sample_pages(load_manifest(a.corpus), a.pages, [(f, int(p)) for f, p in a.must])
    models = a.models.split(",") if a.models else aliases()
    info = model_info()
    only = {m for m, i in info.items() if i.get("text_only")}
    plan = {m: variants_for(m, tuple(a.variants.split(",")), only) for m in models}
    low, high = estimate_plan(refs, plan)
    print(f"{len(refs)} pages, {len(refs) * sum(map(len, plan.values())) * a.repeats} calls {plan}, {a.repeats} repeat(s): estimated "
          f"${low:.2f} to ${high:.2f} (worst-case rate; budget ${a.budget})")  # fmt: skip
    if a.dry_run:
        return
    sink_path = a.out / "calls.jsonl"
    if sink_path.exists() and not a.resume:
        raise SystemExit(
            f"{sink_path} exists: pass --resume to continue it (a fresh start pays again)"
        )
    done, spent = load_done(sink_path)
    _load_dev_env()
    ctx = prepare(a.corpus, refs)
    settings = get_settings().model_copy(update={"llm_timeout_seconds": 240.0, "llm_attempts": 2})
    ctx.update(
        caps={m: i["max_output_tokens"] for m, i in info.items() if "max_output_tokens" in i},
        settings=settings,
        sem=asyncio.Semaphore(2),
        spent=spent,
    )
    a.out.mkdir(parents=True, exist_ok=True)
    with sink_path.open("a") as sink:
        async with httpx.AsyncClient() as http:
            ctx["http"] = http
            for repeat in range(1, a.repeats + 1):
                for ref in refs:  # round-robin over models: a spent budget cuts every model alike
                    for v in sorted({v for vs in plan.values() for v in vs}):
                        todo = [
                            m
                            for m in models
                            if v in plan[m] and call_key(m, v, ref, repeat) not in done
                        ]
                        if not todo:
                            continue
                        if ctx["spent"] >= a.budget:
                            print(f"budget ${a.budget} reached at ${ctx['spent']:.2f}; stopping")
                            return
                        for r in await asyncio.gather(*(one(m, v, ref, repeat, ctx) for m in todo)):
                            sink.write(json.dumps(r) + "\n")
                        sink.flush()
                        print(
                            f"r{repeat} {ref.file[:28]} p{ref.page} {v} spent ${ctx['spent']:.2f}",
                            flush=True,
                        )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--pages", type=int, default=40)
    p.add_argument("--must", action="append", default=[], type=lambda s: s.rsplit(":", 1))
    p.add_argument("--models", help="comma-separated bakeoff-* aliases; default all")
    p.add_argument(
        "--reader",
        default="vision-v1",
        help="vision-v1, or sections-v2,sections-v3,sections-v4 (comma list)",
    )
    p.add_argument(
        "--variants",
        help=f"vision: {','.join(VARIANTS)} (default both); sections: text+image (default) and/or image",
    )
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=2, help="sections reader: calls in flight")
    p.add_argument("--budget", type=Decimal, required=True)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    if a.variants is None and not bakeoff_sections.is_sections(a.reader):
        a.variants = ",".join(VARIANTS)  # the vision reader's default; sections picks its own
    asyncio.run(
        bakeoff_sections.run(a) if bakeoff_sections.is_sections(a.reader) else main_async(a)
    )


if __name__ == "__main__":
    main()
