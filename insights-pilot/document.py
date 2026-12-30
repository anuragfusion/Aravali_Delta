"""Insights pilot, step 2: read the whole guide from its page readings (same model that read the pages).

The model sees every page's headings, block openings, tables' headers and every legend block in full,
and returns the guide's profile, each heading's level across the whole document (and which ones are
repeated page titles to ignore), and the key that explains the marks used in its tables.

usage: document.py MODEL[,MODEL] GUIDE[,GUIDE|all]
"""

import asyncio
import json
import sys

import httpx

from reader import GUIDES, MODELS, ROOT, call, parse_json

DOC_PROMPT = """Below is the outline of a {pages}-page document published by {carrier}, as read page by page.
Each line is a block: page.block, kind, (topic), and its opening words. Tables show title, columns, row count and the marks seen in cells. Legend blocks are given in full.

<<<
{outline}
>>>

Return ONE JSON object and nothing else:
{{"profile": {{
    "carrier": as printed,
    "title": the document's title as printed,
    "program": program or product name as printed, or null,
    "document_kind": "appetite_guide|underwriting_guideline|class_list|product_overview|contact_sheet|other",
    "lines_of_business": [{{"printed": "as printed", "code": "BOP|GL|PROPERTY|WC|AUTO|UMBRELLA|EXCESS|CYBER|DO|EPLI|EO|PROFESSIONAL|INLAND_MARINE|CRIME|FIDUCIARY|BUILDERS_RISK|POLLUTION|MARINE|MANAGEMENT_LIABILITY|OTHER"}}],
    "territory": {{"printed": the words that say where the document applies, or null, "states": [two-letter codes of states the document names as where it applies], "excluded_states": [two-letter codes it names as excluded]}},
    "effective_date": as printed or null,
    "audience": as printed (e.g. "agents", "wholesale brokers") or null,
    "summary": two plain sentences on what the document covers}},
 "headings": [{{"ref": "p3.b1", "level": 1-4, "ignore": false}}],
 "legend": [{{"mark": "the mark as it appears in table cells, e.g. green dot, ●, NA", "meaning": "the meaning printed in the document's key"}}]}}

Rules:
- headings: every heading ref in the outline, with its level in the WHOLE document (1 = top). ignore=true only for a repeated page title or a running header that does not start a new section.
- legend: only meanings the document prints in a key, legend or note. A mark with no printed meaning is left out.
- Only what the document prints; use null or [] when it does not say."""


def outline(model: str, guide: str) -> tuple[str, int]:
    pages = sorted((ROOT / f"runs/{model}/{guide}").glob("p*.json"))
    lines = []
    for f in pages:
        rec = json.loads(f.read_text())
        if not rec.get("ok"):
            lines.append(f"p{rec['page']}: (page not read)")
            continue
        p = rec["parsed"]
        lines.append(f"p{rec['page']} [{p.get('page_role')}] running: {' | '.join(map(str, p.get('running_text') or []))[:160]}")
        for b in p.get("blocks", []):
            ref, kind, topic = f"p{rec['page']}.{b.get('id')}", b.get("kind"), b.get("topic")
            if kind == "table":
                t = b.get("table") or {}
                marks = sorted({c for r in t.get("rows", []) for c in r.get("cells", [])[1:] if c and len(c) < 40 and not any(ch.isdigit() for ch in c)})[:12]
                lines.append(f"{ref} table ({topic}): title={t.get('title')!r} columns={t.get('columns')} rows={len(t.get('rows', []))} marks={marks} legend={t.get('legend')}")
            elif topic == "definitions_legend":
                lines.append(f"{ref} {kind} ({topic}) FULL: {b.get('text')}")
            elif kind == "heading":
                lines.append(f"{ref} heading L{b.get('level')}: {b.get('text')}")
            else:
                lines.append(f"{ref} {kind} ({topic}): {(b.get('text') or '')[:140]}")
    return "\n".join(lines), len(pages)


async def read_document(client, model: str, guide: str) -> str:
    dest = ROOT / f"runs/{model}/{guide}/document.json"
    if dest.exists() and json.loads(dest.read_text()).get("ok"):
        return "cached"
    text, n = outline(model, guide)
    prompt = DOC_PROMPT.format(pages=n, carrier=GUIDES[guide]["carrier"], outline=text)
    record = {"guide": guide, "model": MODELS[model], "attempts": [], "outline_chars": len(text)}
    for _ in range(3):
        try:
            out = await call(client, MODELS[model], [{"role": "user", "content": prompt}], 32000)
            record["attempts"].append({k: out[k] for k in ("finish", "usage", "cost", "secs")})
            record["raw"] = out["text"]
            record["parsed"] = parse_json(out["text"])
            record["ok"] = True
            break
        except Exception as e:
            record["attempts"].append({"error": str(e)[:300]})
            record["ok"] = False
    dest.write_text(json.dumps(record, ensure_ascii=False, indent=1))
    return "ok" if record["ok"] else "FAILED"


async def main() -> None:
    models = sys.argv[1].split(",")
    guides = list(GUIDES) if sys.argv[2] == "all" else sys.argv[2].split(",")
    async with httpx.AsyncClient() as client:
        jobs = [(m, g) for m in models for g in guides]
        res = await asyncio.gather(*(read_document(client, m, g) for m, g in jobs))
    for (m, g), r in zip(jobs, res):
        print(f"{m} {g}: {r}")


if __name__ == "__main__":
    asyncio.run(main())
