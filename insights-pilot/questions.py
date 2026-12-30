"""Insights pilot, test questions: drafted by a third model (Kimi K2.5, not one of the readers) from
the page image and text layer alone, never from any reading. Pages are picked by a fixed rule before
any result is seen: every page of the five small guides; Penn National pages 2, 3 and every 8th page
from 4. A question is kept only when its evidence is found word for word in the page's text layer.

writes questions/checklist.jsonl
"""

import asyncio
import json

import httpx
import pypdfium2 as pdfium

from build import norm
from reader import GUIDES, ROOT, call, parse_json, render, text_layer

DRAFTER = "pilot-kimi-k2-5"
TOPICS = "eligibility, ineligibility, capacity_limits, underwriting_conditions, deductibles, pricing, binding_submission, territory, coverage_features"

PROMPT = """Page {page} of a document published by {carrier}.

PDF TEXT LAYER (exact characters, possibly out of reading order):
<<<
{text}
>>>

You are an insurance agent deciding whether this carrier fits a client's risk. Write up to 3 questions
that THIS page answers, of the kinds agents ask: does the carrier write this business or class (and for
which line), what limits or capacity, what conditions or requirements, deductibles, premium, what is
needed to quote or bind, where it is available, what is excluded, what coverages or endorsements.

Return ONE JSON object and nothing else:
{{"questions": [{{"question": "...", "topic": one of [{topics}], "names_carrier": true or false,
  "evidence": "the exact words on the page that answer it, copied character for character, one contiguous passage of at most 30 words",
  "answer": "the correct answer in one or two sentences, as the page states it",
  "needs_visual": true if the answer depends on a colour, icon or symbol rather than printed words}}]}}

Rules: the answer must be printed on this page; no questions about layout, page numbers, contact details
or marketing; vary the wording the way real agents write (some name the carrier, some do not). A page
with nothing of the kind: {{"questions": []}}."""


def pages_for(guide: str, n: int) -> list[int]:
    if guide == "penn_national":
        return sorted({2, 3, *range(4, n + 1, 8)})
    return list(range(1, n + 1))


async def draft(client, sem, guide: str, doc, page: int) -> list[dict]:
    dest = ROOT / f"questions/raw/{guide}_p{page:03d}.json"
    if dest.exists():
        return json.loads(dest.read_text())
    text = text_layer(doc, page - 1)
    prompt = PROMPT.format(page=page, carrier=GUIDES[guide]["carrier"], text=text, topics=TOPICS)
    msgs = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": render(doc, page - 1)}}, {"type": "text", "text": prompt}]}]
    async with sem:
        for _ in range(3):
            try:
                out = await call(client, DRAFTER, msgs, 8000)
                qs = parse_json(out["text"]).get("questions", [])
                break
            except Exception:
                qs = None
    kept = []
    flat = norm(text)
    for k, q in enumerate(qs or []):
        ev = norm(q.get("evidence", ""))
        q.update({"id": f"{guide}-p{page}-q{k + 1}", "guide": guide, "page": page, "evidence_found": bool(ev) and ev in flat})
        kept.append(q)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(kept, ensure_ascii=False, indent=1))
    return kept


async def main() -> None:
    sem = asyncio.Semaphore(5)
    async with httpx.AsyncClient() as client:
        jobs = []
        for g in GUIDES:
            doc = pdfium.PdfDocument(str(ROOT / f"pdfs/{g}.pdf"))
            jobs += [draft(client, sem, g, doc, p) for p in pages_for(g, len(doc))]
        res = await asyncio.gather(*jobs)
    allq = [q for qs in res for q in qs]
    good = [q for q in allq if q["evidence_found"]]
    (ROOT / "questions/checklist.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in good))
    print(f"drafted {len(allq)}, evidence found on page {len(good)}")


if __name__ == "__main__":
    asyncio.run(main())
