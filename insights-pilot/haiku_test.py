"""Answer test on Haiku 5.5's readings (HAIKU_RULES.md): conditions Ph and PFh on all 261 questions, compared with
T, P and PF (Sonnet) from results/facts_answers.jsonl. writes results/haiku_answers.jsonl and prints a summary."""

import asyncio
import json
from collections import Counter, defaultdict
from math import comb

import httpx
import numpy as np

from answer import one
from facts_test import norm_rows, top_k
from reader import ROOT
from retrieve import embed, load_questions, units_with_vectors


def sign(b: int, c: int) -> float:
    n, k = b + c, min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


async def main() -> None:
    qs = load_questions() + [json.loads(l) for l in (ROOT / "questions/facts.jsonl").open()]
    qvec = await embed([q["question"] for q in qs])
    units = await units_with_vectors("haiku")
    facts = [json.loads(l) for l in (ROOT / "facts/haiku.jsonl").open()]
    fcache = ROOT / "facts/haiku.vec.npy"
    if fcache.exists() and np.load(fcache).shape[0] == len(facts):
        fvec = np.load(fcache)
    else:
        fvec = await embed([f["text"] for f in facts])
        np.save(fcache, fvec)
    U = norm_rows(np.array([u["vec"] for u in units], dtype=np.float32))
    F = norm_rows(fvec.astype(np.float32))
    pool = {**{u["ref"]: u["text"] for u in units}, **{f["ref"]: f["text"] for f in facts}}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        jobs = []
        for q, qv in zip(qs, qvec):
            base = {"qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"), "needs_visual": q.get("needs_visual")}
            ptop = [units[i]["ref"] for i in top_k(U, qv, 5)]
            ftop = [facts[i]["ref"] for i in top_k(F, qv, 5)]
            jobs.append(one(client, sem, q, {**base, "cond": "Ph", "top": ptop}, pool))
            jobs.append(one(client, sem, q, {**base, "cond": "PFh", "top": ptop + ftop}, pool))
        new = list(await asyncio.gather(*jobs))
    (ROOT / "results/haiku_answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in new))
    summarize(new)


def summarize(new: list[dict]) -> None:
    rows = new + [r for r in map(json.loads, (ROOT / "results/facts_answers.jsonl").open()) if r["cond"] in ("T", "P", "PF")]
    V = defaultdict(dict)
    S = {}
    for r in rows:
        V[r["qid"]][r["cond"]] = r["verdict"]
        S[r["qid"]] = r["set"]
    conds = ["T", "P", "PF", "Ph", "PFh"]
    print("pct correct / pct wrong   errors:", dict(Counter(r["verdict"] for r in new if r["verdict"] == "error")))
    for s in ["facts", "checklist", "old", "ALL"]:
        ids = [q for q in V if s == "ALL" or S[q] == s]
        cells = []
        for c in conds:
            vs = [V[q].get(c) for q in ids]
            cells.append(f"{c} {100 * vs.count('correct') / len(ids):5.1f}/{100 * vs.count('wrong') / len(ids):4.1f}")
        print(f"{s:10} n={len(ids):3}  " + "  ".join(cells))
    print("\npaired (gains/losses on 'correct'):")
    for s in ["facts", "checklist", "old", "ALL"]:
        ids = [q for q in V if s == "ALL" or S[q] == s]
        for a, b in (("PFh", "PF"), ("Ph", "P"), ("PFh", "T")):
            g = sum(V[q].get(a) == "correct" and V[q].get(b) != "correct" for q in ids)
            l = sum(V[q].get(a) != "correct" and V[q].get(b) == "correct" for q in ids)
            print(f"  {s:10} {a:3} vs {b:3}: +{g} -{l}  p={sign(g, l):.3f}")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--summary"]:
        summarize([json.loads(l) for l in (ROOT / "results/haiku_answers.jsonl").open()])
    else:
        asyncio.run(main())
