"""Facts test, question set 2 (FACTS_RULES.md): Kimi K2.5 drafts "how much / what is required" questions from
page images. Pages chosen by a fixed keyword rule on the PDF text layer, never from any reading.
writes questions/facts.jsonl
"""

import asyncio
import json
import re

import httpx
import pypdfium2 as pdfium

from build import norm
from questions import DRAFTER
from reader import GUIDES, ROOT, call, parse_json, render, text_layer

KEYWORDS = [r"\$", r"\bminimum\b", r"\bmaximum\b", r"\bup to\b", r"\blimits?\b", r"\bdeductible", r"\bpremium", r"\brequire",
            r"\bmust\b", r"\beligib", r"\bineligib", r"\bexclud", r"\bprohibit", r"\bnot written\b", r"\bbind", r"\bsubmi",
            r"\bapplication", r"\bsprinkler", r"\bconstruction\b", r"\bframe\b", r"\btiv\b", r"\brevenue", r"\bpayroll", r"\bloss", r"\byears?\b"]
TOPICS = "capacity_limits, underwriting_conditions, deductibles, pricing, binding_submission, ineligibility, territory, coverage_features"

PROMPT = """Page {page} of a document published by {carrier}.

PDF TEXT LAYER (exact characters, possibly out of reading order):
<<<
{text}
>>>

You are an insurance agent checking whether this carrier fits a client's risk. Write up to 3 questions that
THIS page answers about: coverage amounts and limits (TIV, per location, per occurrence, aggregate, sublimits,
minimum or maximum), conditions the risk must meet (construction, building age, sprinklers or protection,
occupancy, loss history, revenue, payroll, years in business), deductibles, premium or pricing, what is needed to
quote or bind, what the carrier will not write or excludes, where it is available, and which coverages or
endorsements are offered. Do NOT ask whether a single class is eligible in a class list or grid.

Return ONE JSON object and nothing else:
{{"questions": [{{"question": "...", "topic": one of [{topics}], "names_carrier": true or false,
  "evidence": "the exact words on the page that answer it, copied character for character, one contiguous passage of at most 30 words",
  "answer": "the correct answer in one or two sentences, as the page states it",
  "needs_visual": false}}]}}

Rules: the answer must be printed on this page; no questions about layout, page numbers, contact details or
marketing claims; vary the wording the way real agents write. A page with nothing of the kind: {{"questions": []}}."""


def pick_pages(doc) -> list[int]:
    scored = []
    for i in range(len(doc)):
        t = text_layer(doc, i).lower()
        hits = sum(1 for k in KEYWORDS if re.search(k, t))
        if hits >= 2:
            scored.append((-hits, i + 1))
    return sorted(p for _, p in sorted(scored)[:12])


async def draft(client, sem, guide: str, doc, page: int) -> list[dict]:
    dest = ROOT / f"questions/raw_facts/{guide}_p{page:03d}.json"
    if dest.exists():
        return json.loads(dest.read_text())
    text = text_layer(doc, page - 1)
    msgs = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": render(doc, page - 1)}},
                                         {"type": "text", "text": PROMPT.format(page=page, carrier=GUIDES[guide]["carrier"], text=text, topics=TOPICS)}]}]
    qs = None
    async with sem:
        for _ in range(3):
            try:
                qs = parse_json((await call(client, DRAFTER, msgs, 8000))["text"]).get("questions", [])
                break
            except Exception:
                qs = None
    kept, flat = [], norm(text)
    for k, q in enumerate(qs or []):
        ev = norm(q.get("evidence", ""))
        q.update({"id": f"facts-{guide}-p{page}-q{k + 1}", "guide": guide, "page": page, "evidence_found": bool(ev) and ev in flat, "set": "facts"})
        kept.append(q)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(kept, ensure_ascii=False, indent=1))
    return kept


async def main() -> None:
    sem = asyncio.Semaphore(6)
    jobs, chosen = [], {}
    async with httpx.AsyncClient() as client:
        for g in GUIDES:
            doc = pdfium.PdfDocument(str(ROOT / f"pdfs/{g}.pdf"))
            chosen[g] = pick_pages(doc)
            jobs += [draft(client, sem, g, doc, p) for p in chosen[g]]
        res = await asyncio.gather(*jobs)
    allq = [q for qs in res for q in qs]
    good = [q for q in allq if q["evidence_found"]]
    (ROOT / "questions/facts.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in good))
    print("pages:", chosen)
    print(f"drafted {len(allq)}, evidence found on page {len(good)}")


if __name__ == "__main__":
    asyncio.run(main())
