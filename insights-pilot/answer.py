"""Insights pilot, answer test: what answer would a person get? For every question and condition, a
fixed answering model (Sonnet 4.6, not a reader) answers from the top 5 passages only; a fixed judge
(Kimi K2.5) compares that answer with the reference taken from the page.

verdicts: correct | partial | wrong | not_answered      writes results/answers.jsonl
"""

import asyncio
import json
import sys
from collections import Counter, defaultdict

import httpx

from reader import ROOT, call, parse_json

ANSWERER, JUDGE = "pilot-sonnet-4-6", "pilot-kimi-k2-5"

ANSWER_PROMPT = """An insurance agent asks: {question}

Answer using ONLY the passages below, which come from carrier guides. If they do not contain the
answer, reply exactly "Not stated in the passages." Be brief (one to three sentences) and name the
passage numbers you used.

{passages}"""

JUDGE_PROMPT = """Question: {question}

Reference (from the source page): {reference}
Exact words on the page: "{evidence}"

Candidate answer: {candidate}

Judge the candidate against the reference. Return ONE JSON object and nothing else:
{{"verdict": "correct|partial|wrong|not_answered", "reason": "one short sentence"}}
correct = states the reference's key point; partial = some of it, or hedged; wrong = contradicts it or
gives a different fact; not_answered = says the passages do not state it."""


def texts() -> dict[str, dict[str, str]]:
    out = {"today": {}}
    for l in (ROOT / "today_chunks.jsonl").open():
        r = json.loads(l)
        out["today"][r["ref"]] = r["text"]
    for f in (ROOT / "units").glob("*.jsonl"):
        out[f.stem] = {u["ref"]: u["text"] for u in map(json.loads, f.open())}
    return out


async def one(client, sem, q: dict, row: dict, pool: dict[str, str], temperature: float | None = None) -> dict:
    passages = "\n\n".join(f"[{i + 1}] {pool[ref]}" for i, ref in enumerate(row["top"]))
    ref = q.get("answer") or f'The page says: "{q["evidence"]}"'
    async with sem:
        try:
            a = await call(client, ANSWERER, [{"role": "user", "content": ANSWER_PROMPT.format(question=q["question"], passages=passages)}], 1500, temperature)
            cand = a["text"].strip()
            j = await call(client, JUDGE, [{"role": "user", "content": JUDGE_PROMPT.format(question=q["question"], reference=ref, evidence=q["evidence"], candidate=cand)}], 2000, temperature)
            v = parse_json(j["text"])
            return {**row, "answer": cand, "verdict": v.get("verdict"), "reason": v.get("reason")}
        except Exception as e:
            return {**row, "answer": None, "verdict": "error", "reason": str(e)[:200]}


async def main() -> None:
    qs = {q["id"]: q for q in map(json.loads, (ROOT / "results/questions_used.jsonl").open())}
    rows = [json.loads(l) for l in (ROOT / "results/retrieval.jsonl").open()]
    only = set(sys.argv[1].split(",")) if len(sys.argv) > 1 else None  # re-run these conditions, keep the rest
    kept = []
    if only and (ROOT / "results/answers.jsonl").exists():
        kept = [r for r in map(json.loads, (ROOT / "results/answers.jsonl").open()) if r["cond"] not in only]
        rows = [r for r in rows if r["cond"] in only]
    pools = texts()
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient() as client:
        res = kept + list(await asyncio.gather(*(one(client, sem, qs[r["qid"]], r, pools[r["cond"]]) for r in rows)))
    (ROOT / "results/answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in res))
    tab = defaultdict(Counter)
    for r in res:
        tab[(r["set"], r["cond"])][r["verdict"]] += 1
        if r["set"] == "checklist":
            tab[(f"checklist:{r['topic']}", r["cond"])][r["verdict"]] += 1
    for key in sorted(tab):
        c = tab[key]
        n = sum(c.values())
        print(f"{key[0]:40} {key[1]:7} n={n:3}  correct {100 * c['correct'] / n:5.1f}  partial {100 * c['partial'] / n:5.1f}  "
              f"wrong {100 * c['wrong'] / n:5.1f}  not_answered {100 * c['not_answered'] / n:5.1f}  err {c['error']}")


if __name__ == "__main__":
    asyncio.run(main())
