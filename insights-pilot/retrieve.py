"""Insights pilot, search test: the same questions against (a) today's live dev chunks for the six
guides, with their stored bge-m3 vectors, and (b) each model's insight units, embedded with the same
bge-m3 model. Dense search only, pool = the six guides, so the comparison is about how the guide is
represented, not about filters or the lexical arm.

A result is a hit when it comes from the question's guide and holds >= 90% of the evidence's words.

writes results/retrieval.jsonl (one line per question and condition) and prints the summary
usage: retrieve.py MODEL[,MODEL]
"""

import asyncio
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict

import httpx
import numpy as np

from build import tokens
from reader import GUIDES, KEY, ROOT

EMBED_URL = "http://127.0.0.1:4002/v1/embeddings"
# bge-m3 by default; PILOT_EMBED_MODEL=pilot-titan for the after-merge accuracy test's B-titan control (2026-12-31)
EMBED_MODEL = os.environ.get("PILOT_EMBED_MODEL", "pilot-embed")
OLD_FILES = {"mkt6424": "amtrust_bop", "arch-wholesale": "arch_wholesale", "mk8592": "emc_countrywide",
             "chubb_small-business-appetite-guide": "chubb_sb_2024", "state_appetite_guide_fl": "hartford_fl", "69690cae": "penn_national"}
# The Aravali repo's ops/ folder (its question files): ARAVALI_OPS if set, else the repo beside this folder
# (Aravali_Delta/ops) or around it (../ops, when the pilot is kept inside the repo).
OPS = os.environ.get("ARAVALI_OPS") or next(
    (str(d) for d in (ROOT.parent / "Aravali_Delta" / "ops", ROOT.parent / "ops") if (d / "eval_questions.jsonl").exists()),
    str(ROOT.parent / "Aravali_Delta" / "ops"),
)


def load_questions() -> list[dict]:
    qs = [dict(json.loads(l), set="checklist") for l in (ROOT / "questions/checklist.jsonl").open()]
    for fname in ("eval_questions.jsonl", "eval_questions_development_drafted.jsonl", "eval_questions_validation.jsonl"):
        for l in open(f"{OPS}/{fname}"):
            q = json.loads(l)
            fn = (q.get("file") or "").lower()
            g = next((v for k, v in OLD_FILES.items() if k in fn), None)
            if g and q.get("quote"):
                qs.append({"id": f"old-{q['id']}", "guide": g, "page": q.get("page"), "question": q["question"], "evidence": q["quote"],
                           "answer": None, "topic": q.get("area"), "set": "old", "needs_visual": bool(q.get("visual"))})
    # References corrected against the page (2026-12-21, owner request): applied here so the question files, and the
    # old set in Aravali_Delta/ops, stay as they were. Each fix records the old text and its source.
    fixes_file = ROOT / "questions/reference_fixes.jsonl"
    fixes = {f["id"]: f for f in map(json.loads, fixes_file.open())} if fixes_file.exists() else {}
    for q in qs:
        if q["id"] in fixes:
            q["answer"] = fixes[q["id"]]["answer"]
            q["reference_fixed"] = fixes[q["id"]]["fixed"]
    return qs


def today_chunks() -> list[dict]:
    cache = ROOT / "today_chunks.jsonl"
    if not cache.exists():
        ids = ",".join(f"'{g['source_id']}'" for g in GUIDES.values())
        sql = ("select json_build_object('source_id', c.source_id, 'ref', c.chunk_id, 'kind', c.chunk_kind, 'page', c.page_start, "
               "'text', c.text, 'vec', v.embedding::text) from chunk_ledger c join vector_store v using(chunk_id) "
               f"where c.state='live' and v.embedding_version='e3' and c.source_id in ({ids})")
        out = subprocess.run(["docker", "exec", "aravali-postgres-1", "psql", "-U", "postgres", "-d", "aravali", "-Atc", sql],
                             capture_output=True, text=True, check=True).stdout
        cache.write_text(out)
    by_source = {v["source_id"]: k for k, v in GUIDES.items()}
    rows = []
    for l in cache.open():
        r = json.loads(l)
        r["guide"] = by_source[r.pop("source_id")]
        r["vec"] = json.loads(r["vec"])
        rows.append(r)
    return rows


async def embed(texts: list[str]) -> np.ndarray:
    out = []
    async with httpx.AsyncClient() as c:
        for i in range(0, len(texts), 16):
            r = await c.post(EMBED_URL, headers={"Authorization": f"Bearer {KEY}"}, json={"model": EMBED_MODEL, "input": texts[i : i + 16]}, timeout=600)
            r.raise_for_status()
            out += [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    return np.array(out, dtype=np.float32)


async def units_with_vectors(model: str) -> list[dict]:
    cache = ROOT / f"units/{model}.vec.npy"
    units = [json.loads(l) for l in (ROOT / f"units/{model}.jsonl").open()]
    if cache.exists() and np.load(cache).shape[0] == len(units):
        vecs = np.load(cache)
    else:
        vecs = await embed([u["text"] for u in units])
        np.save(cache, vecs)
    for u, v in zip(units, vecs):
        u["vec"] = v
    return units


def hit(item: dict, q: dict) -> bool:
    if item["guide"] != q["guide"]:
        return False
    ev = Counter(tokens(q["evidence"]))
    have = Counter(tokens(item["text"]))
    total = sum(ev.values())
    return total > 0 and sum(min(n, have[w]) for w, n in ev.items()) / total >= 0.9


def rank(items: list[dict], qvec: np.ndarray, q: dict, k: int = 10) -> tuple[int | None, list[int]]:
    mat = np.array([i["vec"] for i in items], dtype=np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    sims = mat @ (qvec / np.linalg.norm(qvec))
    order = np.argsort(-sims)[:k]
    first = next((r + 1 for r, idx in enumerate(order) if hit(items[idx], q)), None)
    return first, [int(i) for i in order]


async def main() -> None:
    models = sys.argv[1].split(",")
    qs = load_questions()
    qvecs = await embed([q["question"] for q in qs])
    conds = {"today": today_chunks()}
    for m in models:
        conds[m] = await units_with_vectors(m)
    rows = []
    for name, items in conds.items():
        for q, qv in zip(qs, qvecs):
            first, top = rank(items, qv, q)
            rows.append({"cond": name, "qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"),
                         "needs_visual": q.get("needs_visual"), "first": first, "top": [items[i]["ref"] for i in top[:5]]})
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/retrieval.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (ROOT / "results/questions_used.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs))
    summary = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        for key in [(r["cond"], r["set"], "ALL"), (r["cond"], r["set"], r["guide"])] + ([(r["cond"], r["set"], f"topic:{r['topic']}")] if r["set"] == "checklist" else []):
            s = summary[key]
            s[0] += 1
            s[1] += r["first"] is not None and r["first"] <= 1
            s[2] += r["first"] is not None and r["first"] <= 5
    print(f"pool sizes: " + ", ".join(f"{k}={len(v)}" for k, v in conds.items()))
    for key in sorted(summary, key=lambda k: (k[1], k[2], k[0])):
        n, h1, h5 = summary[key]
        print(f"{key[1]:9} {key[2]:34} {key[0]:7} n={n:3}  R@1 {100 * h1 / n:5.1f}  R@5 {100 * h5 / n:5.1f}")


if __name__ == "__main__":
    asyncio.run(main())
