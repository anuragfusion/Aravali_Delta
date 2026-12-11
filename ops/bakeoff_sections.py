"""The bake-off's sections-v2 path: per (page, model) both reads (sections, legend), ONE line in
calls.jsonl. Called by ops.bakeoff_run when `--reader` names sections versions (v2, v3, or both); budget, resume and dry-run are the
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
from core.chunking.sections_schema import PROMPTS
from core.chunking.sections_score import reading_names, score_sections
from core.config.settings import TaskConfig, WrapGeometry, get_settings
from core.config.tasks import Task
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from ops.bakeoff_pages import PageRef, call_key, load_done
from ops.model_bakeoff import _charge

READERS = tuple(PROMPTS)  # every registered sections prompt can be a variant
SYSTEMS = ("vision-v1", *READERS)


def parse_readers(arg: str) -> list[str]:
    """`--reader` is a comma list; vision-v1 cannot share a run with a sections reader (different
    schemas and costs)."""
    got = list(dict.fromkeys(x.strip() for x in arg.split(",")))
    if bad := [x for x in got if x not in SYSTEMS]:
        raise SystemExit(f"--reader: unknown {', '.join(bad)} (choose from {', '.join(SYSTEMS)})")
    if "vision-v1" in got and len(got) > 1:
        raise SystemExit("--reader: vision-v1 cannot be mixed with a sections reader in one run")
    return got


TEXT_IMAGE = "text+image"  # the page text and the PNG: the original sections input
IMAGE = "image"  # the PNG only; verification still runs on the page's text layer
INPUTS = (TEXT_IMAGE, IMAGE)


def parse_inputs(arg: str | None) -> list[str]:
    """`--variants` for a sections reader: text+image (the default, so an old command line is
    unchanged) and/or image."""
    got = list(dict.fromkeys(x.strip() for x in (arg or TEXT_IMAGE).split(",")))
    if bad := [x for x in got if x not in INPUTS]:
        raise SystemExit(f"--variants: unknown {', '.join(bad)} (choose from {', '.join(INPUTS)})")
    return got


def key_slot(version: str, inp: str) -> str:
    """The call key's variant slot: the bare version for text+image (old files still resume)."""
    return version if inp == TEXT_IMAGE else f"{version}|{IMAGE}"


def is_sections(arg: str) -> bool:
    return parse_readers(arg)[0] in READERS


async def one(model: str, ref: PageRef, repeat: int, versions: list[str],  # noqa: PLR0913
              ctx: dict[str, Any], inp: str = TEXT_IMAGE) -> list[dict[str, Any]]:  # fmt: skip
    """One line per sections version; the legend is read once and shared, its cost on the first line.
    `inp` is what the model is sent: text+image, or the PNG alone (no page text in the data block)."""
    from ops.bakeoff_run import model_settings

    spend: dict[str, SpendRecord] = {}

    async def sink(r: SpendRecord) -> None:
        spend[str(r.trace_id)] = r

    settings = model_settings(ctx["settings"], model, ctx["caps"]).model_copy(update={"task_models": {
        **ctx["settings"].task_models, Task.EXTRACT: TaskConfig(alias=model)}})  # fmt: skip
    scopes = [CallScope("GLOBAL", str(uuid7())) for _ in range(len(versions) + 1)]
    png, page = ctx["png"][(ref.sha, ref.page)], ctx["page"][(ref.sha, ref.page)]
    wrap = ctx["settings"].label_wrap or WrapGeometry()  # B5 scored on every read, live or not
    base = {"model": model, "legend_prompt_version": LEGEND_VERSION, "carrier": ref.carrier,
            "file": ref.file, "sha": ref.sha, "page": ref.page, "repeat": repeat}  # fmt: skip
    lines = [base | {"reader": v, "variant": key_slot(v, inp), "input": inp, "prompt_version": v,
                     "ok": True, "error": None} for v in versions]  # fmt: skip
    with_text = inp == TEXT_IMAGE
    secs: list[Any] = []
    t0 = time.monotonic()
    try:
        async with ctx["sem"]:
            gw = ctx["gateway"](settings, sink)
            for v, scope in zip(versions, scopes, strict=False):
                secs.append(
                    await llm_read_page(gw, page, png, scope, version=v, with_text=with_text)
                )
            leg = await llm_read_legend(gw, page, png, scopes[-1], with_text=with_text)
        for line, sec in zip(lines, secs, strict=True):
            line["score"] = dataclasses.asdict(score_sections(sec, leg, page))
            line["score_wrap"] = dataclasses.asdict(score_sections(sec, leg, page, wrap))
            line["names"] = reading_names(sec, page)
            line["failures"] = {"sections": sec.failure, "legend": leg.failure}
    except Exception as exc:  # a failed call is a result, not a crash
        for line in lines:
            line |= {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    secs_ = round(time.monotonic() - t0, 1)
    for i, line in enumerate(lines):
        mine = [scopes[i], scopes[-1]] if i == 0 else [scopes[i]]  # the shared legend counted once
        recs = [spend[s.trace_id] for s in mine if s.trace_id in spend]
        cost = sum((_charge(r) for r in recs), Decimal(0))
        ctx["spent"] += cost
        line |= {"seconds": secs_, "cost_usd": float(cost),
                 "prompt_tokens": sum(r.prompt_tokens for r in recs),
                 "completion_tokens": sum(r.completion_tokens for r in recs)}  # fmt: skip
    return lines


async def loop(
    refs: list[PageRef], models: list[str], ctx: dict[str, Any], sink_path: Path
) -> None:
    """ctx carries `repeats` and `budget` beside the pages, images and gateway factory."""
    repeats, budget = ctx["repeats"], ctx["budget"]
    versions = ctx.get("versions", ["sections-v2"])
    inputs = ctx.get("inputs", [TEXT_IMAGE])
    done, ctx["spent"] = load_done(sink_path)
    with sink_path.open("a") as sink:
        for repeat in range(1, repeats + 1):
            for ref in refs:
                todo = {(m, i): [v for v in versions
                                 if call_key(m, key_slot(v, i), ref, repeat) not in done]
                        for m in models for i in inputs}  # fmt: skip
                todo = {k: vs for k, vs in todo.items() if vs}
                if not todo:
                    continue
                if ctx["spent"] >= budget:
                    print(f"budget ${budget} reached at ${ctx['spent']:.2f}; stopping")
                    return
                got = await asyncio.gather(
                    *(one(m, ref, repeat, vs, ctx, i) for (m, i), vs in todo.items())
                )
                for r in (x for lines in got for x in lines):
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
    versions, inputs = parse_readers(a.reader), parse_inputs(a.variants)
    reads = len(versions) + 1  # each version once, plus the one shared legend read
    low, high = estimate(refs, len(models) * reads, tuple(inputs))
    print(f"{len(refs)} pages, {len(refs) * len(models) * reads * len(inputs) * a.repeats} calls, "
          f"{a.repeats} repeat(s), inputs {', '.join(inputs)}, "
          f"{len(versions)} sections version(s) counted ({', '.join(versions)}; the estimate and the "
          f"budget cap cover every one): estimated ${low:.2f} to ${high:.2f} "
          f"(worst-case rate; budget ${a.budget})")  # fmt: skip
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
            settings=settings, sem=asyncio.Semaphore(getattr(a, "concurrency", 2)),
            gateway=lambda s, sink: LlmGateway(s, http, sink),
        )  # fmt: skip
        ctx |= {"repeats": a.repeats, "budget": a.budget, "versions": versions, "inputs": inputs}
        await loop(refs, models, ctx, sink_path)
