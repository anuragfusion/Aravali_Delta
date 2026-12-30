"""Insights pilot, step 1: read every page of a guide into blocks and facts (schema v1, SCHEMA.md).

Each page goes to the model as an image plus its PDF text layer. Replies are cached per model, guide
and page under runs/<model>/<guide>/pNNN.json, so a rerun only reads what is missing. Every call is
logged to runs/spend.jsonl with its tokens and the gateway's cost.

usage: reader.py MODEL[,MODEL] GUIDE[,GUIDE|all] [--pages 1,3] [--conc 4]
"""

import argparse
import asyncio
import base64
import io
import json
import os
import pathlib
import re
import time

import httpx
import pypdfium2 as pdfium

ROOT = pathlib.Path(__file__).parent
KEY = (ROOT / "proxy/.key").read_text().strip()
URL = os.environ.get("PILOT_URL", "http://127.0.0.1:4002") + "/v1/chat/completions"
MODELS = {"sonnet": "pilot-sonnet-5-5", "qwen": "pilot-qwen3-vl", "haiku": "pilot-haiku-5-5"}
GUIDES = json.loads((ROOT / "guides.json").read_text())
SPEND = ROOT / "runs/spend.jsonl"

SYSTEM = (
    "You are an experienced commercial insurance underwriter who turns one page of a carrier's guide "
    "into structured data, the way a careful agent reads it. You copy wording exactly and never add "
    "anything the page does not print."
)

PAGE_PROMPT = """Page {page} of {pages} of a document published by {carrier}.

PDF TEXT LAYER of this page (exact characters, possibly out of reading order; empty when the page is an image):
<<<
{text}
>>>

Read the page image as a person would and return ONE JSON object and nothing else:
{{"page_role": "cover|contents|body|grid|legend|contacts|back_cover|blank",
  "running_text": [lines repeated as page header or footer: titles, page numbers, copyright, form numbers],
  "blocks": [... in reading order ...],
  "facts": [...]}}

BLOCKS
- Every piece of text on the page belongs to exactly one block or to running_text. Do not skip text, do not summarise, do not merge separate items.
- Block: {{"id": "b1", "kind": "heading|paragraph|list_item|table|note|caption", "level": 1-4 for a heading else null, "text": exact wording (omit for tables), "topic": one topic}}
- Copy wording exactly as printed, using the text layer for spelling. Keep every number, $ amount and symbol. Join a word hyphenated across a line break.
- Reading order: follow columns, boxes and sidebars as a reader would.
- Table (any grid of rows and columns, including class lists with a column per line of business):
  {{"id": "b4", "kind": "table", "topic": "...", "table": {{"title": printed title or null, "columns": [headers as printed], "rows": [{{"cells": [one string per column]}}], "legend": [{{"symbol": "...", "meaning": "..."}}]}}}}
  - One row per printed row. A group or category row that spans the table: the group text in the first cell and "" in the others.
  - A cell that shows a symbol, icon, tick, dot or colour: write the mark and its key meaning, e.g. "● Target" or "green dot: Preferred". Use a key printed on this page; with no key on this page, describe the mark exactly ("green dot") and do not guess a meaning.
  - Empty cell: "".
- Topics (pick the best fit):
  eligibility (what the carrier wants or accepts); ineligibility (risks, classes or operations not written, prohibited, out of appetite); capacity_limits (limits, TIV, values, minimum or maximum amounts, aggregates, sublimits); underwriting_conditions (requirements the risk must meet: construction, building age, sprinklers/alarms/protection, occupancy, loss history, revenue or sales, payroll, years in business); deductibles; pricing (premium, rates); binding_submission (what is needed to quote or bind, referral, authority, submission documents); territory (where available or not); coverage_features (coverages, endorsements, extensions, forms, coinsurance, valuation); product_overview (what the program is and who it is for); definitions_legend (keys, legends, definitions); contacts; marketing; other

FACTS: statements a person would use to decide whether this carrier fits a risk.
- Fact: {{"type": "appetite|exclusion|limit|condition|deductible|premium|binding|territory|coverage", "subject": business, class, risk or coverage it is about, as printed, or null, "line": line of business as printed or null, "territory": place as printed or null, "level": appetite level as printed (e.g. "Target", "Refer to underwriting") or null, "statement": one plain sentence restating the fact, "amount": number or null, "amount_max": number or null, "unit": "USD|percent|years|count|other" or null, "operator": "max|min|range|equals|requires|excludes" or null, "quote": the exact words on the page that state it, "block": id of the block it comes from}}
- Only what the page prints. Never infer a state, line, class, amount or level that is not printed with the fact; use null.
- Do not turn table rows into facts (the table keeps them). Do take facts from a table's title, notes and footnotes.
- One fact per distinct statement. A printed list under one heading (e.g. "Ineligible risks:") gives one fact per listed item.
- A page with no such statements: "facts": []."""


def render(doc: pdfium.PdfDocument, i: int, long_side: int = 2000) -> str:
    page = doc[i]
    w, h = page.get_size()
    img = page.render(scale=long_side / max(w, h)).to_pil().convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    if buf.tell() > 3_500_000:  # Bedrock's per-image ceiling is about 3.75 MB
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def text_layer(doc: pdfium.PdfDocument, i: int) -> str:
    return doc[i].get_textpage().get_text_range().replace("\r\n", "\n").replace("\r", "\n")


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start : end + 1])


async def call(client: httpx.AsyncClient, alias: str, messages: list, max_tokens: int, temperature: float | None = None) -> dict:
    """temperature: None sends none (the provider's default, as every call before 2026-12-21 did)."""
    t = time.time()
    body_out = {"model": alias, "max_tokens": max_tokens, "messages": messages}
    if temperature is not None:
        body_out["temperature"] = temperature
    r = await client.post(
        URL,
        headers={"Authorization": f"Bearer {KEY}"},
        json=body_out,
        timeout=900,
    )
    secs = round(time.time() - t, 1)
    body = r.json()
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {json.dumps(body)[:300]}")
    choice = body["choices"][0]
    out = {
        "text": choice["message"]["content"] or "",
        "finish": choice.get("finish_reason"),
        "usage": body.get("usage", {}),
        "cost": float(r.headers.get("x-litellm-response-cost") or 0),
        "secs": secs,
    }
    with SPEND.open("a") as f:
        f.write(json.dumps({"alias": alias, "cost": out["cost"], "usage": out["usage"], "secs": secs, "at": time.time()}) + "\n")
    return out


async def read_page(client, sem, model: str, guide: str, doc, i: int) -> str:
    dest = ROOT / f"runs/{model}/{guide}/p{i + 1:03d}.json"
    if dest.exists() and json.loads(dest.read_text()).get("ok"):
        return "cached"
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = text_layer(doc, i)
    prompt = PAGE_PROMPT.format(page=i + 1, pages=len(doc), carrier=GUIDES[guide]["carrier"], text=text)
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": render(doc, i)}}, {"type": "text", "text": prompt}]},
    ]
    record = {"guide": guide, "page": i + 1, "model": MODELS[model], "attempts": []}
    async with sem:
        for attempt in range(3):
            try:
                out = await call(client, MODELS[model], messages, 32000)
                record["attempts"].append({k: out[k] for k in ("finish", "usage", "cost", "secs")})
                record["raw"] = out["text"]
                record["parsed"] = parse_json(out["text"])
                record["ok"] = True
                break
            except Exception as e:  # off-schema reply or gateway error: try again, keep the reason
                record["attempts"].append({"error": str(e)[:300]})
                record["ok"] = False
                if "maximum allowed size" in str(e):  # some models take a smaller request: send a 1600 px JPEG
                    page_img = doc[i].render(scale=1600 / max(doc[i].get_size())).to_pil().convert("RGB")
                    buf = io.BytesIO()
                    page_img.save(buf, format="JPEG", quality=85)
                    messages[1]["content"][0]["image_url"]["url"] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
                    record["image"] = "jpeg-1600"
    dest.write_text(json.dumps(record, ensure_ascii=False, indent=1))
    return "ok" if record["ok"] else "FAILED"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("models")
    ap.add_argument("guides")
    ap.add_argument("--pages", default="")
    ap.add_argument("--conc", type=int, default=4)
    a = ap.parse_args()
    models = a.models.split(",")
    guides = list(GUIDES) if a.guides == "all" else a.guides.split(",")
    async with httpx.AsyncClient() as client:
        jobs = []
        for model in models:
            sem = asyncio.Semaphore(a.conc)  # per model, so one model's slowness never starves the other
            for g in guides:
                doc = pdfium.PdfDocument(str(ROOT / f"pdfs/{g}.pdf"))
                pages = [int(p) - 1 for p in a.pages.split(",")] if a.pages else range(len(doc))
                jobs += [(model, g, i, read_page(client, sem, model, g, doc, i)) for i in pages]
        results = await asyncio.gather(*(j[3] for j in jobs))
    for (model, g, i, _), res in zip(jobs, results):
        if res != "cached":
            print(f"{model} {g} p{i + 1}: {res}")


if __name__ == "__main__":
    asyncio.run(main())
