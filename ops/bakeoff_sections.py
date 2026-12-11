"""The bake-off's sections-v2 path: per (page, model) both reads (sections, legend), ONE line in
calls.jsonl. Called by ops.bakeoff_run when `--reader sections-v2`; budget, resume and dry-run are the
same rules as there. No model name is in code. What a line counts is core/chunking/sections_score.py."""

import asyncio
import dataclasses
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from core.chunking.legend_schema import PROMPT_VERSION as LEGEND_VERSION
from core.chunking.read_page import llm_read_legend, llm_read_page
from core.chunking.sections_schema import PROMPT_VERSION as SECTIONS_VERSION
from core.chunking.sections_score import score_sections
from core.config.settings import TaskConfig, get_settings
from core.config.tasks import Task
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from ops.bakeoff_pages import PageRef, call_key, load_done
from ops.model_bakeoff import _charge

READER = "sections-v2"
VARIANT = READER  # the call key's variant: one way to read, the page text and the image together


async def one(model: str, ref: PageRef, repeat: int, ctx: dict[str, Any]) -> dict[str, Any]:
    from ops.bakeoff_run import model_settings

    spend: dict[str, SpendRecord] = {}

    async def sink(r: SpendRecord) -> None:
        spend[str(r.trace_id)] = r

    settings = model_settings(ctx["settings"], model, ctx["caps"]).model_copy(update={"task_models": {
        **ctx["settings"].task_models, Task.EXTRACT: TaskConfig(alias=model)}})  # fmt: skip
    scopes = [CallScope("GLOBAL", str(uuid7())) for _ in range(2)]
    png, page = ctx["png"][(ref.sha, ref.page)], ctx["page"][(ref.sha, ref.page)]
    line: dict[str, Any] = {"reader": READER, "model": model, "variant": VARIANT,
        "prompt_version": SECTIONS_VERSION, "legend_prompt_version": LEGEND_VERSION,
        "carrier": ref.carrier, "file": ref.file, "sha": ref.sha, "page": ref.page,
        "repeat": repeat, "ok": True, "error": None}  # fmt: skip
    t0 = time.monotonic()
    try:
        async with ctx["sem"]:
            gw = ctx["gateway"](settings, sink)
            sec = await llm_read_page(gw, page, png, scopes[0])
            leg = await llm_read_legend(gw, page, png, scopes[1])
        line["score"] = dataclasses.asdict(score_sections(sec, leg, page))
        line["failures"] = {"sections": sec.failure, "legend": leg.failure}
    except Exception as exc:  # a failed call is a result, not a crash
        line |= {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    recs = [spend[s.trace_id] for s in scopes if s.trace_id in spend]
    cost = sum((_charge(r) for r in recs), Decimal(0))
    ctx["spent"] += cost
    return line | {"seconds": round(time.monotonic() - t0, 1), "cost_usd": float(cost),
                   "prompt_tokens": sum(r.prompt_tokens for r in recs),
                   "completion_tokens": sum(r.completion_tokens for r in recs)}  # fmt: skip


async def loop(
    refs: list[PageRef], models: list[str], ctx: dict[str, Any], sink_path: Path
) -> None:
    """ctx carries `repeats` and `budget` beside the pages, images and gateway factory."""
    repeats, budget = ctx["repeats"], ctx["budget"]
    done, ctx["spent"] = load_done(sink_path)
    with sink_path.open("a") as sink:
        for repeat in range(1, repeats + 1):
            for ref in refs:
                todo = [m for m in models if call_key(m, VARIANT, ref, repeat) not in done]
                if not todo:
                    continue
                if ctx["spent"] >= budget:
                    print(f"budget ${budget} reached at ${ctx['spent']:.2f}; stopping")
                    return
                for r in await asyncio.gather(*(one(m, ref, repeat, ctx) for m in todo)):
                    sink.write(json.dumps(r) + "\n")
                sink.flush()
                print(
                    f"r{repeat} {ref.file[:28]} p{ref.page} spent ${ctx['spent']:.2f}", flush=True
                )


async def run(a: Any) -> None:
    from ops.bakeoff_pages import load_manifest, sample_pages
    from ops.bakeoff_run import estimate, prepare
    from ops.model_bakeoff import aliases, model_info
    from ops.vision_probe import _load_dev_env

    refs = sample_pages(load_manifest(a.corpus), a.pages, [(f, int(p)) for f, p in a.must])
    models = a.models.split(",") if a.models else aliases()
    info = model_info()
    low, high = estimate(refs, len(models) * 2, ("text+image",))  # two reads of each page
    print(f"{len(refs)} pages, {len(refs) * len(models) * 2 * a.repeats} calls, {a.repeats} repeat(s): "
          f"estimated ${low:.2f} to ${high:.2f} (worst-case rate; budget ${a.budget})")  # fmt: skip
    if a.dry_run:
        return
    sink_path = a.out / "calls.jsonl"
    if sink_path.exists() and not a.resume:
        raise SystemExit(
            f"{sink_path} exists: pass --resume to continue it (a fresh start pays again)"
        )
    _load_dev_env()
    ctx = prepare(a.corpus, refs)
    settings = get_settings().model_copy(update={"llm_timeout_seconds": 240.0, "llm_attempts": 2})
    a.out.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient() as http:
        ctx.update(
            caps={m: i["max_output_tokens"] for m, i in info.items() if "max_output_tokens" in i},
            settings=settings, sem=asyncio.Semaphore(2),
            gateway=lambda s, sink: LlmGateway(s, http, sink),
        )  # fmt: skip
        ctx |= {"repeats": a.repeats, "budget": a.budget}
        await loop(refs, models, ctx, sink_path)
