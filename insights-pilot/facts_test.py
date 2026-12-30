"""Facts test (FACTS_RULES.md): conditions T, P, F, PF, S on the checklist, older and facts question sets.
T and P answers for the checklist and older sets are reused from results/answers.jsonl (same retrieval, prompts,
answerer and judge); everything else is computed here. writes results/facts_answers.jsonl and prints a summary.
"""

import asyncio
import json
from collections import Counter, defaultdict
from math import comb

import httpx
import numpy as np

from answer import one
from reader import GUIDES, ROOT, call, parse_json
from retrieve import embed, load_questions, today_chunks, units_with_vectors

READER = "pilot-sonnet-4-6"
TYPES = ["appetite", "exclusion", "limit", "condition", "deductible", "premium", "binding", "territory", "coverage"]
READ_PROMPT = """An insurance agent asks: {q}

Carriers in scope: {carriers}.
Return ONE JSON object and nothing else:
{{"carrier": the carrier's name exactly as in the list if the question names it, else null,
  "types": the kinds of fact that could answer it, chosen from {types}}}"""


def top_k(mat: np.ndarray, qv: np.ndarray, k: int, allowed: np.ndarray | None = None) -> list[int]:
    sims = mat @ (qv / np.linalg.norm(qv))
    if allowed is not None:
        sims = np.where(allowed, sims, -np.inf)
    return [int(i) for i in np.argsort(-sims)[:k] if np.isfinite(sims[i])]


def norm_rows(vecs: np.ndarray) -> np.ndarray:
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


async def main() -> None:
    qs = load_questions() + [dict(json.loads(l)) for l in (ROOT / "questions/facts.jsonl").open()]
    qvec = await embed([q["question"] for q in qs])
    today = today_chunks()
    units = await units_with_vectors("sonnet")
    facts = [json.loads(l) for l in (ROOT / "facts/sonnet.jsonl").open()]
    fcache = ROOT / "facts/sonnet.vec.npy"
    if fcache.exists() and np.load(fcache).shape[0] == len(facts):
        fvec = np.load(fcache)
    else:
        fvec = await embed([f["text"] for f in facts])
        np.save(fcache, fvec)
    T = norm_rows(np.array([t["vec"] for t in today], dtype=np.float32))
    U = norm_rows(np.array([u["vec"] for u in units], dtype=np.float32))
    F = norm_rows(fvec.astype(np.float32))
    pools = {"T": {t["ref"]: t["text"] for t in today}, "P": {u["ref"]: u["text"] for u in units}, "F": {f["ref"]: f["text"] for f in facts}}
    pools["PF"] = {**pools["P"], **pools["F"]}
    pools["S"] = pools["F"]
    carriers = sorted({g["carrier"] for g in GUIDES.values()})
    f_carrier = np.array([f["carrier"] for f in facts])
    f_type = np.array([f["type"] for f in facts])

    reused = {(r["qid"], {"today": "T", "sonnet": "P"}[r["cond"]]): r for r in map(json.loads, (ROOT / "results/answers.jsonl").open()) if r["cond"] in ("today", "sonnet")}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        async def read_q(q):
            async with sem:
                try:
                    out = await call(client, READER, [{"role": "user", "content": READ_PROMPT.format(q=q["question"], carriers=", ".join(carriers), types=TYPES)}], 400)
                    return parse_json(out["text"])
                except Exception:
                    return {}
        reads = await asyncio.gather(*(read_q(q) for q in qs))
        jobs, rows = [], []
        for q, qv, rd in zip(qs, qvec, reads):
            base = {"qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"), "needs_visual": q.get("needs_visual")}
            car = rd.get("carrier") if rd.get("carrier") in carriers else None
            types = [t for t in rd.get("types") or [] if t in TYPES]
            mask = np.ones(len(facts), dtype=bool)
            if car:
                mask &= f_carrier == car
            if types:
                mask &= np.isin(f_type, types)
            if mask.sum() < 3:
                mask = None
            tops = {
                "T": [today[i]["ref"] for i in top_k(T, qv, 5)],
                "P": [units[i]["ref"] for i in top_k(U, qv, 5)],
                "F": [facts[i]["ref"] for i in top_k(F, qv, 10)],
                "S": [facts[i]["ref"] for i in top_k(F, qv, 10, mask)],
            }
            tops["PF"] = tops["P"] + tops["F"][:5]
            for cond, top in tops.items():
                if (q["id"], cond) in reused:
                    rows.append({**reused[(q["id"], cond)], "cond": cond})
                    continue
                jobs.append(one(client, sem, q, {**base, "cond": cond, "top": top, "read": {"carrier": car, "types": types} if cond == "S" else None}, pools[cond]))
        rows += list(await asyncio.gather(*jobs))
    (ROOT / "results/facts_answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

    def pct(c, k):
        n = sum(c.values())
        return 100 * c[k] / n if n else 0
    tab = defaultdict(Counter)
    by_q = defaultdict(dict)
    for r in rows:
        by_q[r["qid"]][r["cond"]] = r["verdict"]
        groups = [r["set"], "ALL"] + ([f"{r['set']}:non-eligibility"] if r["set"] == "checklist" and r["topic"] != "eligibility" else []) + [f"{r['set']}:{r['topic']}"]
        for g in groups:
            tab[(g, r["cond"])][r["verdict"]] += 1
    for g in sorted({k[0] for k in tab}):
        line = [f"{g:38}"]
        for cond in ["T", "P", "F", "PF", "S"]:
            c = tab[(g, cond)]
            if c:
                line.append(f"{cond} {pct(c, 'correct'):5.1f}/{pct(c, 'wrong'):4.1f}")
        print(f"{line[0]} n={sum(tab[(g, 'P')].values()):3}  " + "  ".join(line[1:]))

    def sign(b, c):
        n, k = b + c, min(b, c)
        return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    print("\npaired vs P (gains/losses, sign test), correct = 'correct' verdict:")
    for s in ["facts", "checklist", "old"]:
        ids = [q for q in by_q if q.startswith("facts-") == (s == "facts") and (s == "facts" or next(r for r in rows if r["qid"] == q)["set"] == s)]
        for cond in ["T", "F", "PF", "S"]:
            g = sum(by_q[q].get(cond) == "correct" and by_q[q].get("P") != "correct" for q in ids)
            l = sum(by_q[q].get(cond) != "correct" and by_q[q].get("P") == "correct" for q in ids)
            print(f"  {s:9} {cond:2} vs P: +{g} -{l}  p={sign(g, l):.3f}")


if __name__ == "__main__":
    asyncio.run(main())
