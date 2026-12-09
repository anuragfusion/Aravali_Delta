"""PROTOTYPE: read the same real guide pages with several models and score each against the golden
cells (ADR 0018 method, ADR 0028 schema). Dev only, needs the stack (make dev).

    uv run python -m ops.model_bakeoff OUT_DIR [--budget 18] [--repeats 2]

Models are the `bakeoff-*` aliases in ops/litellm/config.yaml (no fallbacks, so a failure is that model's).
Every call is written to OUT_DIR/calls.jsonl with its verified statements and rejections, for a
second reader to compare. Truth is the deterministic chunker's cells on the same page: it is a
reference, not an oracle (a statement it lacks is "extra", not automatically wrong).
"""

import argparse
import asyncio
import json
import time
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import yaml

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.parse import parse_pdf, render_pages
from core.chunking.pipeline import read_pdf
from core.chunking.vision import check_reading, norm, read_page
from core.config.settings import TaskConfig, get_settings
from core.config.tasks import Task
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord
from ops.vision_probe import DPI, _load_dev_env

SAMPLES = Path("tests/fixtures/samples")
PAGES = {  # (file, page): chosen where the golden cells are plentiful and the legends differ
    ("amtrust-small-business-appetite-guide-mkt6404.pdf", 1): "AmTrust small",
    ("amtrust-small-business-appetite-guide-mkt6404.pdf", 2): "AmTrust small",
    ("travelers-select-accounts-appetite-guide.pdf", 7): "Travelers",
    ("travelers-select-accounts-appetite-guide.pdf", 10): "Travelers",
    ("cna-small-business-2026-appetite-guide.pdf", 2): "CNA",
    ("cna-small-business-2026-appetite-guide.pdf", 3): "CNA",
    ("chubb-small-business-appetite-guide-2024.pdf", 1): "Chubb 2024",
    ("biberk-appetite-guide-commercial-lines-2021.pdf", 1): "biBERK",
    ("biberk-appetite-guide-commercial-lines-2021.pdf", 3): "biBERK",
    ("amtrust-bop-appetite-guide-mkt6424.pdf", 2): "AmTrust BOP",
    ("amtrust-bop-appetite-guide-mkt6424.pdf", 4): "AmTrust BOP",
    ("chubb-access-small-business-appetite-guide-2026.pdf", 1): "Chubb Access",
}
# When a model's gateway cost is 0 (not in LiteLLM's price map) this worst-case rate is charged, so the
# budget can only be over-counted, never under-counted. USD per million tokens.
FALLBACK_IN, FALLBACK_OUT = Decimal("3"), Decimal("15")


def aliases() -> list[str]:
    cfg = yaml.safe_load(Path("ops/litellm/config.yaml").read_text())
    return [m["model_name"] for m in cfg["model_list"] if m["model_name"].startswith("bakeoff-")]


def model_info() -> dict[str, dict[str, Any]]:
    """Per alias facts about a provider (`text_only`, `max_output_tokens`): data in the config, not code."""
    cfg = yaml.safe_load(Path("ops/litellm/config.yaml").read_text())
    return {
        m["model_name"]: m.get("model_info") or {}
        for m in cfg["model_list"]
        if m["model_name"].startswith("bakeoff-")
    }


def golden(file: str, page: int) -> set[tuple[str, str, str]]:
    doc, analysis = read_pdf((SAMPLES / file).read_bytes())
    chunks = chunk_document(doc, analysis, ChunkConfig("carrier_published"), boilerplate(doc))
    return {
        (norm(c.row_label), norm(c.column_label), norm(c.meaning))
        for ch in chunks
        for c in ch.cells
        if c.page == page
    }


@dataclass
class Call:
    model: str
    file: str
    page: int
    repeat: int
    ok: bool
    error: str | None
    seconds: float
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    golden_n: int
    read_n: int
    matched: int
    rejected: int
    findings: list[str]
    legend: list[str]
    statements: list[list[str]]


def _score(read: set[tuple[str, str, str]], truth: set[tuple[str, str, str]]) -> int:
    return len(read & truth)


def _charge(rec: SpendRecord | None) -> Decimal:
    if rec is None:
        return Decimal(0)
    if rec.cost > 0:
        return rec.cost
    return (rec.prompt_tokens * FALLBACK_IN + rec.completion_tokens * FALLBACK_OUT) / 1_000_000


async def one(model: str, key: tuple[str, int], repeat: int, ctx: dict[str, Any]) -> Call:
    file, page_no = key
    truth = ctx["truth"][key]
    spend: dict[str, SpendRecord] = {}

    async def sink(r: SpendRecord) -> None:
        spend[str(r.trace_id)] = r

    s = ctx["settings"].model_copy(
        update={
            "task_models": {**ctx["settings"].task_models, Task.EXTRACT: TaskConfig(alias=model)}
        }
    )
    scope = CallScope("GLOBAL", str(uuid7()))
    t0 = time.monotonic()
    base: dict[str, Any] = {"model": model, "file": file, "page": page_no, "repeat": repeat}
    try:
        async with ctx["sem"]:
            gw = LlmGateway(s, ctx["http"], sink)
            reading = await read_page(gw, ctx["png"][key], scope)
        result = check_reading(reading, ctx["page_obj"][key])
        read = {(norm(x.row), norm(x.column), norm(x.value)) for x in result.statements}
        rec = spend.get(scope.trace_id)
        charge = _charge(rec)
        ctx["spent"] += charge
        return Call(
            **base, ok=True, error=None, seconds=round(time.monotonic() - t0, 1),
            prompt_tokens=rec.prompt_tokens if rec else 0,
            completion_tokens=rec.completion_tokens if rec else 0,
            cost_usd=float(charge), golden_n=len(truth), read_n=len(result.statements),
            matched=_score(read, truth), rejected=len(result.rejected),
            findings=[f.code for f in result.findings],
            legend=[f"{i.key}={i.meaning}" for i in reading.legend],
            statements=[[x.row, x.column, x.value] for x in result.statements],
        )  # fmt: skip
    except Exception as exc:  # a failed call is a result, not a crash
        rec = spend.get(scope.trace_id)
        charge = _charge(rec)
        ctx["spent"] += charge
        return Call(
            **base, ok=False, error=f"{type(exc).__name__}: {str(exc)[:80]} {getattr(exc, 'detail', '') or ''}"[:240],
            seconds=round(time.monotonic() - t0, 1), prompt_tokens=0, completion_tokens=0,
            cost_usd=float(charge), golden_n=len(truth), read_n=0, matched=0, rejected=0,
            findings=[], legend=[], statements=[],
        )  # fmt: skip


def prepare() -> dict[str, Any]:
    ctx: dict[str, Any] = {"truth": {}, "png": {}, "page_obj": {}}
    for file, page_no in PAGES:
        data = (SAMPLES / file).read_bytes()
        ctx["truth"][(file, page_no)] = golden(file, page_no)
        ctx["png"][(file, page_no)] = render_pages(data, [page_no], dpi=DPI)[page_no]
        ctx["page_obj"][(file, page_no)] = parse_pdf(data, target_pages=str(page_no)).pages[0]
    return ctx


async def main_async(out: Path, budget: Decimal, repeats: int) -> None:
    _load_dev_env()
    ctx = prepare()
    settings = get_settings().model_copy(update={"llm_timeout_seconds": 240.0, "llm_attempts": 2})
    ctx.update(settings=settings, sem=asyncio.Semaphore(2), spent=Decimal(0))
    models = aliases()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "calls.jsonl").open("a") as sink:
        async with httpx.AsyncClient() as http:
            ctx["http"] = http
            for repeat in range(1, repeats + 1):
                for (
                    key
                ) in PAGES:  # round-robin over models, so a spent budget cuts every model alike
                    if ctx["spent"] >= budget:
                        print(f"budget {budget} reached at {ctx['spent']:.2f}; stopping")
                        return
                    calls = await asyncio.gather(*(one(m, key, repeat, ctx) for m in models))
                    for c in calls:
                        sink.write(json.dumps(asdict(c)) + "\n")
                    sink.flush()
                    print(
                        f"r{repeat} {key[0][:22]} p{key[1]} spent ${ctx['spent']:.2f}", flush=True
                    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--budget", type=Decimal, default=Decimal(18))
    p.add_argument("--repeats", type=int, default=2)
    a = p.parse_args()
    asyncio.run(main_async(a.out, a.budget, a.repeats))


if __name__ == "__main__":
    main()
