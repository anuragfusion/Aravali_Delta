"""Dynamic reader, evaluation (DYNAMIC_RULES.md).

  answer     G6: the pilot's 261 questions, pool = the six pilot guides, dense top 5 chunks + top 5 parameter
             cards, answered by Sonnet 4.6 and judged by Kimi K2.5 exactly as in the pilot (run with
             PILOT_URL=http://127.0.0.1:4003). Writes out/answers.jsonl and prints the summary.
  types      reported: each guide's parameter names placed on the pilot's 9 fixed fact types (prompt file
             param_types.txt). Writes out/param_types.json.
  showcase   filtered search over the 12 guides, dev today vs new, for a few questions read into keys the way
             the console would. Writes out/showcase.md.
"""

import asyncio
import json
import pathlib
import subprocess
import sys
from collections import Counter, defaultdict
from math import comb

import httpx
import numpy as np

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from answer import one  # noqa: E402
from reader import call, parse_json  # noqa: E402
from retrieve import embed, load_questions  # noqa: E402

import prompts as P  # noqa: E402

GUIDES = json.loads((HERE / "guides.json").read_text())
OUT = HERE / "out"
PILOT = [g for g, m in GUIDES.items() if m["pilot"]]


def docs(guides: list[str]) -> dict:
    return {g: json.loads((OUT / f"{g}.json").read_text()) for g in guides}


async def vectors(name: str, texts: list[str]) -> np.ndarray:
    f = OUT / f"{name}.vec.npy"
    if f.exists() and np.load(f).shape[0] == len(texts):
        v = np.load(f)
    else:
        v = await embed(texts)
        np.save(f, v)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def top(mat: np.ndarray, q: np.ndarray, k: int, allowed: np.ndarray | None = None) -> list[int]:
    s = mat @ (q / np.linalg.norm(q))
    if allowed is not None:
        s = np.where(allowed, s, -np.inf)
    return [int(i) for i in np.argsort(-s)[:k] if np.isfinite(s[i])]


def sign(b: int, c: int) -> float:
    n, k = b + c, min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


# ---------- G6 ----------
async def answer() -> None:
    d = docs(PILOT)
    chunks = [c for g in PILOT for c in d[g]["chunks"]]
    params = [v for g in PILOT for v in d[g]["params"]]
    C = await vectors("pilot_chunks", [c["text"] for c in chunks])
    V = await vectors("pilot_params", [v["text"] for v in params])
    qs = load_questions() + [json.loads(l) for l in (HERE.parent / "questions/facts.jsonl").open()]
    qv = await embed([q["question"] for q in qs])
    pool = {**{c["ref"]: c["text"] for c in chunks}, **{v["ref"]: v["text"] for v in params}}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        rows = await asyncio.gather(*(
            one(client, sem, q, {"qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"), "cond": "DYN",
                                 "top": [chunks[i]["ref"] for i in top(C, v, 5)] + [params[i]["ref"] for i in top(V, v, 5)]}, pool)
            for q, v in zip(qs, qv)))
    (OUT / "answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    summarize(rows)


def summarize(rows: list[dict]) -> None:
    old = [json.loads(l) for l in (HERE.parent / "results/haiku_answers.jsonl").open() if json.loads(l)["cond"] == "PFh"]
    old += [json.loads(l) for l in (HERE.parent / "results/facts_answers.jsonl").open() if json.loads(l)["cond"] == "T"]
    V, S = defaultdict(dict), {}
    for r in rows + old:
        V[r["qid"]][r["cond"]] = r["verdict"]
        S[r["qid"]] = r["set"]
    print("errors:", sum(r["verdict"] == "error" for r in rows))
    for s in ["facts", "checklist", "old", "ALL"]:
        ids = [q for q in V if "DYN" in V[q] and (s == "ALL" or S[q] == s)]
        cells = []
        for c in ("T", "PFh", "DYN"):
            vs = [V[q].get(c) for q in ids]
            cells.append(f"{c} {100 * vs.count('correct') / len(ids):5.1f}/{100 * vs.count('wrong') / len(ids):4.1f}")
        print(f"{s:10} n={len(ids):3}  " + "  ".join(cells))
    ids = [q for q in V if "DYN" in V[q]]
    for a, b in (("DYN", "PFh"), ("DYN", "T")):
        g = sum(V[q].get(a) == "correct" and V[q].get(b) != "correct" for q in ids)
        l = sum(V[q].get(a) != "correct" and V[q].get(b) == "correct" for q in ids)
        print(f"  {a} vs {b}: +{g} -{l}  p={sign(g, l):.3f}")
    n = len(ids)
    pc = 100 * sum(V[q]["DYN"] == "correct" for q in ids) / n
    pw = 100 * sum(V[q]["DYN"] == "wrong" for q in ids) / n
    print(f"G6 {'PASS' if pc >= 66.0 and pw <= 11.0 else 'FAIL'}: correct {pc:.1f} (bar 66.0), wrong {pw:.1f} (bar 11.0)")


# ---------- reported: parameter names vs the 9 fixed types ----------
async def types() -> None:
    d = docs(list(GUIDES))
    out = {}
    async with httpx.AsyncClient() as client:
        async def one_guide(g):
            names = sorted({str(v["parameter"]) for v in d[g]["params"] if v.get("parameter")} |
                           {str(x.get("name")) for x in d[g]["parameters_named"] if isinstance(x, dict) and x.get("name")})
            if not names:
                return g, []
            r = await call(client, "pilot-haiku-5-5", [{"role": "user", "content": P.fill("param_types", names="\n".join(names))}], 8000)
            return g, parse_json(r["text"]).get("types") or []
        for g, t in await asyncio.gather(*(one_guide(g) for g in GUIDES)):
            out[g] = t
    (OUT / "param_types.json").write_text(json.dumps({"prompt": P.version("param_types"), "types": out}, ensure_ascii=False, indent=1))
    tot = Counter()
    for g, t in out.items():
        c = Counter(x.get("type") for x in t)
        tot.update(c)
        none = [x["name"] for x in t if x.get("type") == "none"]
        print(f"{g}: {len(t)} names, none={c['none']}  e.g. {none[:6]}")
    print("all:", dict(tot))


# ---------- showcase: filtered search, dev today vs new ----------
QUESTIONS = [
    {"q": "Does The Hartford write a businessowners policy for dental offices in Texas?", "state": "US-TX", "line": "BOP"},
    {"q": "Which carriers write artisan contractors in California?", "state": "US-CA", "line": None},
    {"q": "What restaurants does The Hartford want in Florida?", "state": "US-FL", "line": None},
    {"q": "Workers compensation for auto repair and service shops", "state": None, "line": "WC"},
    {"q": "What is the maximum property limit or TIV a carrier will write?", "state": None, "line": "PROPERTY"},
]


def label(item: dict, state: str | None, line: str | None) -> str:
    """matched / excluded (about that state, never in it) / side (states or line not stated) / out."""
    if state:
        if state in item["excluded"]:
            return "excluded"
        if item["states"]:
            if state in item["states"] or "US-ALL" in item["states"]:
                pass
            else:
                return "out"
        elif item["excluded"]:
            return "side:not_in_exclusion_list"
        else:
            return "side:state_not_stated"
    if line:
        if item["lines"] and line not in item["lines"]:
            return "out"
        if not item["lines"]:
            return "side:line_not_stated"
    return "matched"


def dev_chunks() -> list[dict]:
    ids = ",".join(f"'{m['source_id']}'" for m in GUIDES.values())
    sql = ("select json_build_object('source_id', c.source_id, 'ref', c.chunk_id, 'page', c.page_start, 'text', c.text, "
           "'mode', c.jurisdiction_mode, 'jur', c.jurisdictions, 'excl', c.jurisdiction_exclusions, 'lob', v.lob_codes, 'vec', v.embedding::text) "
           "from chunk_ledger c join vector_store v using(chunk_id) where c.state='live' and v.embedding_version='e3' "
           f"and c.source_id in ({ids})")
    cache = OUT / "dev_chunks.jsonl"
    if not cache.exists():
        cache.write_text(subprocess.run(["docker", "exec", "aravali-postgres-1", "psql", "-U", "postgres", "-d", "aravali", "-Atc", sql],
                                        capture_output=True, text=True, check=True).stdout)
    by_src = {m["source_id"]: g for g, m in GUIDES.items()}
    rows = []
    for l in cache.open():
        r = json.loads(l)
        blind = r["mode"] in ("unknown", "varies_unspecified")
        rows.append({"guide": by_src[r["source_id"]], "ref": r["ref"], "page": r["page"], "text": r["text"],
                     "states": [] if blind else (r["jur"] or []), "excluded": r["excl"] or [], "lines": r["lob"] or [],
                     "vec": json.loads(r["vec"])})
    return rows


async def showcase() -> None:
    d = docs(list(GUIDES))
    new = [c for g in GUIDES for c in d[g]["chunks"]] + [v for g in GUIDES for v in d[g]["params"]]
    N = await vectors("all_items", [x["text"] for x in new])
    dev = dev_chunks()
    D = np.array([r["vec"] for r in dev], dtype=np.float32)
    D = D / np.linalg.norm(D, axis=1, keepdims=True)
    qv = await embed([x["q"] for x in QUESTIONS])
    md = ["# Showcase: filtered search, dev today vs the dynamic reader", "",
          "Twelve guides. The question is read into keys (state, line) as the console would; the filter runs first, "
          "then dense search (bge-m3) ranks inside it. Labels: matched, excluded (the text names that state as an "
          "exception), side lists (state or line not stated), out (stated for other states or lines only).", ""]
    for x, v in zip(QUESTIONS, qv):
        md += [f"## {x['q']}", f"keys: state={x['state']}, line={x['line']}", ""]
        for name, items, mat in (("dev today", dev, D), ("dynamic", new, N)):
            labs = [label(it, x["state"], x["line"]) for it in items]
            c = Counter(l.split(":")[0] if l.startswith("side") else l for l in labs)
            cs = Counter(l for l in labs if l.startswith("side"))
            md.append(f"**{name}**: matched {c['matched']}, excluded {c['excluded']}, side {c['side']} {dict(cs)}, out {c['out']}")
            ok = np.array([l in ("matched", "excluded") for l in labs])
            for i in top(mat, v, 4, ok):
                it = items[i]
                src = it.get("state_source", "dev")
                body = it["text"].replace("\n", " › ")[:260]
                md.append(f"- [{labs[i]}; states from {src}] {it['guide']} p{it['page']}: {body}")
            if not ok.any():
                side = np.array([l.startswith("side") for l in labs])
                for i in top(mat, v, 2, side):
                    md.append(f"- side list [{labs[i]}] {items[i]['guide']} p{items[i]['page']}: {items[i]['text'].replace(chr(10), ' › ')[:200]}")
            md.append("")
    (OUT / "showcase.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "answer":
        asyncio.run(answer())
    elif step == "summary":
        summarize([json.loads(l) for l in (OUT / "answers.jsonl").open()])
    elif step == "types":
        asyncio.run(types())
    elif step == "showcase":
        asyncio.run(showcase())
