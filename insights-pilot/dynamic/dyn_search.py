"""Dynamic reader, search side (step 2, scratch, free: local bge-m3 only, no paid call).

Asks one thing: for each of the answer test's 261 questions, is the passage that holds the evidence among the 10
passages the answerer is shown? The answerer and judge are not called; the paid answer test runs only on the variant
picked here, and only after the owner says so.

Gold passage (test-only, like the truth grids): an item of the question's guide holding >= 80% of the evidence's
words, on the question's page; if no item on that page does, any page of that guide. Questions with no such item are
left out and counted.

Variants (the 10 passages shown):
  base      today's G6 search: dense top 5 chunks + dense top 5 cards, separately
  one       dense over chunks and cards as one list, top 10
  twin      as one, but a row and its card are one slot (the card is shown: it holds the printed row too)
  bm25      word search (BM25, written here) over the same slots
  rrf       dense and word search merged by reciprocal rank (k = 60, fixed, not tuned)
  rrf_car   rrf, kept to one carrier when the question names one; the names come from the guides' own carrier
            field, a name word counts when it is in that carrier's passages and almost never in the others'

Split: questions are halved by a hash of their id. Pick on dev, then read test once.

usage: ../.venv/bin/python dyn_search.py [show]       (from insights-pilot/dynamic; `show` lists every changed question)
       ../.venv/bin/python dyn_search.py listset      rrf's 10 passages for questions/list_questions.jsonl
       ../.venv/bin/python dyn_search.py segset       rrf's 10 passages for questions/segment_questions.jsonl
       ../.venv/bin/python dyn_search.py unseenset    rrf's 10 passages for questions/list_unseen.jsonl (EMC, Chubb)
       ../.venv/bin/python dyn_search.py fill         section fill (DYNAMIC_RULES.md, "Section fill"): rrf's 10 with a
                                                      list section shown whole in slot 1 when rank 1 is one of its
                                                      passages; search_rrf_fill[_listset|_segset].jsonl. The default
                                                      10 since 2026-12-28 (owner): run it after the three above
       DYN_OUT=<variant> ../.venv/bin/python dyn_search.py reembed <base>   a variant folder assembled with another
                                                      reading-side setting (e.g. DYN_HEAD_LEVELS=all): base's vector kept
                                                      for each unchanged text, changed texts embedded again; then run
                                                      the four above with the same DYN_OUT
       DYN_OUT=<variant> ../.venv/bin/python dyn_search.py compare <base>   the fill's 10, base against the variant
writes out_<tag>/search_<variant>.jsonl (the 10 refs per question) and out_<tag>/search_summary.txt
"""

import asyncio
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict

import numpy as np

from dyn_eval import PILOT, all_questions, docs, sign, top, vectors
from paths import HERE, OUT

sys.path.insert(0, str(HERE.parent))
from build import tokens  # noqa: E402

K = 10
LONG = 50  # how far down a ranked list the gold passage is looked for, to say how near a miss was
GOLD_COVER = 0.8
RRF_K = 60


def split(qid: str) -> str:
    return "dev" if int(hashlib.md5(qid.encode()).hexdigest(), 16) % 2 == 0 else "test"


def cover(ev: Counter, text: str) -> float:
    have = Counter(tokens(text))
    total = sum(ev.values())
    return sum(min(n, have[w]) for w, n in ev.items()) / total if total else 0.0


def gold(q: dict, items: list[dict]) -> tuple[set[str], str]:
    ev = Counter(tokens(q.get("evidence") or ""))
    if not ev:
        return set(), "no evidence words"
    mine = [it for it in items if it["guide"] == q["guide"]]
    page = int(q["page"]) if str(q.get("page") or "").isdigit() else None
    on_page = {it["ref"] for it in mine if it["page"] == page and cover(ev, it["text"]) >= GOLD_COVER} if page else set()
    if on_page:
        return on_page, "page"
    anywhere = {it["ref"] for it in mine if cover(ev, it["text"]) >= GOLD_COVER}
    return anywhere, ("guide" if anywhere else "none")


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.2, b: float = 0.75):
        self.docs = [Counter(tokens(t)) for t in texts]
        self.len = np.array([sum(d.values()) for d in self.docs], dtype=np.float32)
        self.avg = float(self.len.mean())
        df = Counter(w for d in self.docs for w in d)
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}
        self.post = defaultdict(list)
        for i, d in enumerate(self.docs):
            for w, f in d.items():
                self.post[w].append((i, f))
        self.k1, self.b = k1, b

    def scores(self, query: str) -> np.ndarray:
        s = np.zeros(len(self.docs), dtype=np.float32)
        for w in set(tokens(query)):
            idf = self.idf.get(w)
            if idf is None:
                continue
            for i, f in self.post[w]:
                s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


def carrier_words(slots: list[dict]) -> dict[str, set[str]]:
    """For each carrier, the words of its own name that mark it: in at least half of its passages and in under 1% of
    the other carriers' passages. Read from the guides' carrier field and passage text, nothing listed by hand."""
    by = defaultdict(list)
    for s in slots:
        by[s["carrier"]].append(set(tokens(s["text"])))
    out = {}
    for c, mine in by.items():
        others = [t for o, ts in by.items() if o != c for t in ts]
        keep = set()
        for w in set(tokens(c)):
            inside = sum(w in t for t in mine) / len(mine)
            outside = sum(w in t for t in others) / max(1, len(others))
            if inside >= 0.5 and outside < 0.01:
                keep.add(w)
        out[c] = keep
    return out


def named_carrier(question: str, words: dict[str, set[str]]) -> str | None:
    qs = set(tokens(question))
    hits = [c for c, ws in words.items() if ws & qs]
    return hits[0] if len(hits) == 1 else None


def ranks(scores: np.ndarray) -> np.ndarray:
    r = np.empty(len(scores), dtype=np.int64)
    r[np.argsort(-scores, kind="stable")] = np.arange(len(scores))
    return r


QSETS = {"listset": ("list_questions.jsonl", "list_questions"),  # test-only sets: question file, vector cache name
         "segset": ("segment_questions.jsonl", "segment_questions"),
         "unseenset": ("list_unseen.jsonl", "list_unseen")}  # EMC and Chubb, from the truth-grid drafts (2026-12-29)


async def main(show: bool, qset: str | None = None) -> None:
    d = docs(PILOT)
    chunks = [c for g in PILOT for c in d[g]["chunks"]]
    params = [v for g in PILOT for v in d[g]["params"]]
    C = await vectors("pilot_chunks", [c["text"] for c in chunks])
    V = await vectors("pilot_params", [v["text"] for v in params])
    if qset:  # a test-only question set (from the truth grids): only rrf's 10 passages are written
        qs = [json.loads(l) for l in (HERE.parent / "questions" / QSETS[qset][0]).open()]
        Q = await vectors(QSETS[qset][1], [q["question"] for q in qs])
    else:
        qs = all_questions()
        Q = await vectors("questions", [q["question"] for q in qs])

    # one list of every item, and the slots (a row and its card share one; the card is shown)
    items = chunks + params
    M = np.vstack([C, V])
    by_ref = {it["ref"]: i for i, it in enumerate(items)}
    slot_of, slots = {}, []
    for i, it in enumerate(items):
        key = it["ref"][:-5] if it["ref"].endswith(".card") else it["ref"]
        if key not in slot_of:
            slot_of[key] = len(slots)
            slots.append({"key": key, "members": []})
        slots[slot_of[key]]["members"].append(i)
    for s in slots:
        shown = next((m for m in s["members"] if items[m]["ref"].endswith(".card")), s["members"][0])
        s.update(ref=items[shown]["ref"], text=items[shown]["text"], carrier=items[shown]["carrier"], guide=items[shown]["guide"])
    item_slot = np.empty(len(items), dtype=np.int64)
    for j, s in enumerate(slots):
        for m in s["members"]:
            item_slot[m] = j
    bm = BM25([s["text"] for s in slots])
    words = carrier_words(slots)
    slot_carrier = np.array([s["carrier"] for s in slots])

    def slot_dense(qv: np.ndarray) -> np.ndarray:
        s = M @ qv
        best = np.full(len(slots), -np.inf, dtype=np.float32)
        np.maximum.at(best, item_slot, s)
        return best

    def topk(scores: np.ndarray, allowed: np.ndarray | None = None) -> list[int]:
        if allowed is not None:
            scores = np.where(allowed, scores, -np.inf)
        return [int(i) for i in np.argsort(-scores, kind="stable")[:LONG] if np.isfinite(scores[i])]

    def shown(variant: str, q: dict, qv: np.ndarray) -> list[str]:
        if variant == "base":
            return [chunks[i]["ref"] for i in top(C, qv, 5)] + [params[i]["ref"] for i in top(V, qv, 5)]
        if variant == "one":
            return [items[i]["ref"] for i in np.argsort(-(M @ qv))[:LONG]]
        dense = slot_dense(qv)
        if variant == "twin":
            return [slots[i]["ref"] for i in topk(dense)]
        word = bm.scores(q["question"])
        if variant == "bm25":
            return [slots[i]["ref"] for i in topk(word)]
        fused = 1 / (RRF_K + ranks(dense)) + 1 / (RRF_K + ranks(word))
        if variant == "rrf":
            return [slots[i]["ref"] for i in topk(fused)]
        c = named_carrier(q["question"], words)
        return [slots[i]["ref"] for i in topk(fused, slot_carrier == c if c else None)]

    if qset:
        (OUT / f"search_rrf_{qset}.jsonl").write_text("".join(json.dumps({"qid": q["id"], "top": shown("rrf", q, qv)[:K]}) + "\n" for q, qv in zip(qs, Q)))
        print(f"rrf passages for {len(qs)} questions -> {OUT / f'search_rrf_{qset}.jsonl'}")
        return
    variants = ["base", "one", "twin", "bm25", "rrf", "rrf_car"]
    G, why = {}, Counter()
    for q in qs:
        g, w = gold(q, items)
        why[w] += 1
        if g:
            G[q["id"]] = g | {r[:-5] for r in g if r.endswith(".card")} | {r + ".card" for r in g if r + ".card" in by_ref}

    # v10's final verdicts (t0 + both re-judged batches), to read the changes against
    verdict = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / "t0_DYN.jsonl").open())}
    for b in ("v10-13", "tp-11"):
        for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
            if r["cond"] == "DYN":
                verdict[r["qid"]] = r["verdict"]

    res = {v: {} for v in variants}
    first = {v: {} for v in variants}
    for v in variants:
        rows = []
        for q, qv in zip(qs, Q):
            ranked = shown(v, q, qv)
            refs = ranked[:K]
            res[v][q["id"]] = bool(G.get(q["id"]) and set(refs) & G[q["id"]])
            first[v][q["id"]] = next((r + 1 for r, x in enumerate(ranked) if x in G.get(q["id"], ())), None)
            rows.append({"qid": q["id"], "top": refs, "first_gold": first[v][q["id"]]})
        (OUT / f"search_{v}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    named = Counter(named_carrier(q["question"], words) for q in qs)
    wrong_named = [q["id"] for q in qs if (c := named_carrier(q["question"], words)) and c != d[q["guide"]]["carrier"]]
    lines = [f"questions {len(qs)}; gold found: on the page {why['page']}, elsewhere in the guide {why['guide']}, "
             f"none {why['none']}, no evidence words {why['no evidence words']}",
             f"carrier words: {json.dumps({c: sorted(w) for c, w in words.items()})}",
             f"questions naming one carrier: {sum(n for c, n in named.items() if c)}; naming a carrier other than "
             f"their guide's: {len(wrong_named)} {wrong_named[:8]}",
             "", f"gold among the {K} shown (questions with a gold passage)"]
    for part in ("dev", "test", "all"):
        ids = [q["id"] for q in qs if q["id"] in G and (part == "all" or split(q["id"]) == part)]
        cells = [f"{v} {100 * sum(res[v][i] for i in ids) / len(ids):5.1f}" for v in variants]
        lines.append(f"  {part:5} n={len(ids):3}  " + "  ".join(cells))
    lines.append("")
    ids = [q["id"] for q in qs if q["id"] in G]
    for v in variants[1:]:
        g = sum(res[v][i] and not res["base"][i] for i in ids)
        l = sum(not res[v][i] and res["base"][i] for i in ids)
        bad = [i for i in ids if verdict.get(i) == "wrong"]
        fixed = sum(res[v][i] and not res["base"][i] for i in bad)
        lost_right = sum(not res[v][i] and res["base"][i] and verdict.get(i) == "correct" for i in ids)
        lines.append(f"  {v:8} vs base: +{g} -{l} p={sign(g, l):.3f};  of v10's {len(bad)} wrong with gold: gold newly shown {fixed};"
                     f"  of v10's right: gold no longer shown {lost_right}")
    by_set = defaultdict(list)
    for q in qs:
        if q["id"] in G:
            by_set[q["set"]].append(q["id"])
    lines.append("")
    for s, sids in sorted(by_set.items()):
        lines.append(f"  set {s:9} n={len(sids):3}  " + "  ".join(f"{v} {100 * sum(res[v][i] for i in sids) / len(sids):5.1f}" for v in variants))
    lines.append("")
    for v in variants[1:]:
        miss = [first[v][i] for i in ids if not res[v][i]]
        near = sum(1 for r in miss if r and r <= 20)
        far = sum(1 for r in miss if r and r > 20)
        lines.append(f"  {v:8} gold not shown {len(miss)}: rank 11-20 {near}, 21-{LONG} {far}, beyond {LONG} {miss.count(None)}")
    left = [i for i in ids if verdict.get(i) == "wrong" and not res["rrf"][i]]
    lines.append(f"  v10 wrong, gold still not shown by rrf: " + ", ".join(f"{i} (rank {first['rrf'][i]})" for i in left))
    if show:
        lines.append("")
        for q in qs:
            if q["id"] in G and len({res[v][q['id']] for v in variants}) > 1:
                lines.append(f"  {q['id']:34} {split(q['id']):4} v10 {verdict.get(q['id'], '?'):8} " +
                             " ".join(f"{v}={'Y' if res[v][q['id']] else '.'}" for v in variants))
    (OUT / "search_summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


# ---------- section fill (DYNAMIC_RULES.md, "Section fill", owner 2026-12-28) ----------

def section_key(it: dict) -> tuple:
    return it["guide"], it["page"], tuple(it.get("section_path") or [])


def list_sections(chunks: list[dict]) -> dict[tuple, list[str]]:
    """(guide, page, section path) -> its members' refs in the reader's page order: the passages under one non-empty
    section path on one page, not table rows, when at least 3 of them are list items (the reader's kind)."""
    groups, items = defaultdict(list), defaultdict(int)
    for c in chunks:
        k = section_key(c)
        if c["kind"] == "table_row" or not k[2]:
            continue
        groups[k].append(c["ref"])
        items[k] += c["kind"] == "list_item"
    return {k: v for k, v in groups.items() if items[k] >= 3}


def section_fill(ranked: list[str], item: dict[str, dict], sections: dict[tuple, list[str]]) -> tuple[list[str], tuple | None]:
    """rank 1 a member of a list section, or a value card under its path on its page -> slot 1 is the whole section
    ("section:<rank-1 ref>"), its other members and value cards leave the ranking, ranks 2 on fill slots 2-10. A grid
    row or row card never triggers. Otherwise the first 10 as ranked."""
    first = item[ranked[0]]
    k = section_key(first)
    if k not in sections or not (first["ref"] in sections[k] or first.get("kind") == "value"):
        return ranked[:K], None
    mem = set(sections[k])
    rest = [r for r in ranked[1:] if not (section_key(item[r]) == k and (r in mem or item[r].get("kind") == "value"))]
    return [f"section:{ranked[0]}"] + rest[:K - 1], k


def section_text(k: tuple, sections: dict[tuple, list[str]], item: dict[str, dict]) -> str:
    """The section as one passage: the first member's heading line once, then each member's text after its heading line
    (a member with another heading line keeps it), in page order."""
    texts = [item[r]["text"] for r in sections[k]]
    head = texts[0].split("\n", 1)[0]
    body = [t.split("\n", 1)[1] if "\n" in t and t.split("\n", 1)[0] == head else t for t in texts]
    return head + "\n" + "\n".join(body)


async def fill_main() -> None:
    """Writes out_<tag>/search_rrf_fill.jsonl, _fill_listset.jsonl, _fill_segset.jsonl: {"qid", "top", "section"}. The rrf
    ranking is rebuilt here as in main (dense bge-m3 from the cached vectors + BM25, k = 60, a row and its card one
    slot) and must give main's saved 10 for every question, or nothing is written."""
    d = docs(PILOT)
    chunks = [c for g in PILOT for c in d[g]["chunks"]]
    params = [v for g in PILOT for v in d[g]["params"]]
    C = await vectors("pilot_chunks", [c["text"] for c in chunks])
    V = await vectors("pilot_params", [v["text"] for v in params])
    items = chunks + params
    item = {it["ref"]: it for it in items}
    M = np.vstack([C, V])
    slot_of, slots = {}, []
    for i, it in enumerate(items):
        key = it["ref"][:-5] if it["ref"].endswith(".card") else it["ref"]
        if key not in slot_of:
            slot_of[key] = len(slots)
            slots.append({"key": key, "members": []})
        slots[slot_of[key]]["members"].append(i)
    for s in slots:
        shown = next((m for m in s["members"] if items[m]["ref"].endswith(".card")), s["members"][0])
        s.update(ref=items[shown]["ref"], text=items[shown]["text"])
    item_slot = np.empty(len(items), dtype=np.int64)
    for j, s in enumerate(slots):
        for m in s["members"]:
            item_slot[m] = j
    bm = BM25([s["text"] for s in slots])
    sections = list_sections(chunks)

    def ranked(question: str, qv: np.ndarray) -> list[str]:
        dense = np.full(len(slots), -np.inf, dtype=np.float32)
        np.maximum.at(dense, item_slot, M @ qv)
        fused = 1 / (RRF_K + ranks(dense)) + 1 / (RRF_K + ranks(bm.scores(question)))
        return [slots[i]["ref"] for i in np.argsort(-fused, kind="stable")[:LONG + 30]]

    sets = {"": (all_questions(), "questions", "search_rrf.jsonl")}
    for qset, (qfile, vname) in QSETS.items():
        sets[f"_{qset}"] = ([json.loads(l) for l in (HERE.parent / "questions" / qfile).open()], vname, f"search_rrf_{qset}.jsonl")
    out, off = {}, 0
    for suffix, (qs, vname, saved_name) in sets.items():
        Q = await vectors(vname, [q["question"] for q in qs])
        saved = {r["qid"]: r["top"] for r in map(json.loads, (OUT / saved_name).open())}
        rows = []
        for q, qv in zip(qs, Q):
            rk = ranked(q["question"], qv)
            off += rk[:K] != saved[q["id"]]
            top10, k = section_fill(rk, item, sections)
            rows.append({"qid": q["id"], "top": top10, "section": list(k[:2]) + [list(k[2])] if k else None})
        out[suffix] = rows
        print(f"search_rrf_fill{suffix}: {len(rows)} questions, filled {sum(r['section'] is not None for r in rows)}")
    if off:
        print(f"rebuilt rrf differs from the saved 10 for {off} questions: nothing written")
        return
    for suffix, rows in out.items():
        (OUT / f"search_rrf_fill{suffix}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"list sections: {len(sections)}; written to {OUT}")


# ---------- a reading-side variant in its own folder (DYNAMIC_RULES.md, "Full heading path", 2026-12-29) ----------

def _pilot(folder, part: str) -> list[dict]:
    return [x for g in PILOT for x in json.loads((folder / f"{g}.json").read_text())[part]]


def y_has(y: dict, at: dict) -> bool:
    return y["text"] in at


async def reembed_main(base: str) -> None:
    """The pilot guides' passages and cards in this folder (DYN_OUT) keep <base>'s cached vector where their text is
    unchanged; each changed text is embedded again (bge-m3 through the proxy, local). Some unchanged texts are embedded
    again first and must match the cache (cosine >= 0.999), or nothing is written. The question vector caches and the
    files main reads are copied from <base>."""
    import shutil
    from dyn_eval import embed
    B = HERE / base
    if B.resolve() == OUT.resolve():
        raise SystemExit("base is this folder: set DYN_OUT to the variant")
    out = {}
    for name, part in (("pilot_chunks", "chunks"), ("pilot_params", "params")):
        a, b = _pilot(B, part), _pilot(OUT, part)
        va = np.load(B / f"{name}.vec.npy")
        assert va.shape[0] == len(a), f"{name}: cache does not fit {base}"
        # an item keeps <base>'s vector where <base> has the same text (by text, so a guide read again with its
        # blocks numbered anew keeps every unchanged text's vector; v14, 2026-12-30); otherwise it is embedded again
        at = {}
        for i, x in enumerate(a):
            at.setdefault(x["text"], i)
        ch = [j for j, y in enumerate(b) if y["text"] not in at]
        rest = [j for j in range(len(b)) if y_has(b[j], at)]
        same = rest[:: max(1, len(rest) // 16)][:16]
        e = await embed([b[j]["text"] for j in same])
        cos = min(float(e[k] @ va[at[b[j]["text"]]] / np.linalg.norm(e[k]) / np.linalg.norm(va[at[b[j]["text"]]])) for k, j in enumerate(same))
        print(f"{name}: {len(ch)} of {len(b)} texts not in {base} ({len(a)} there); {len(same)} unchanged embedded again, "
              f"lowest cosine to the cache {cos:.5f}")
        if cos < 0.999:
            raise SystemExit("the embedder does not reproduce the cache: nothing written")
        v = np.zeros((len(b), va.shape[1]), dtype=va.dtype)
        for j, y in enumerate(b):
            if y["text"] in at:
                v[j] = va[at[y["text"]]]
        if ch:
            v[ch] = await embed([b[j]["text"] for j in ch])
        out[name] = v
    for name, v in out.items():
        np.save(OUT / f"{name}.vec.npy", v)
    for f in ("questions.vec.npy", "list_questions.vec.npy", "segment_questions.vec.npy", "t0_DYN.jsonl",
              "t0_rejudged_v10-13.jsonl", "t0_rejudged_tp-11.jsonl"):
        shutil.copy(B / f, OUT / f)
    print(f"written to {OUT}")


def compare_main(base: str) -> None:
    """The fill's 10 in <base> against this folder's: gold in the 10 on the 261 (gold from <base>'s passages, so both
    are scored alike; dev, test, all; sign test), the questions that gain or lose it, and how many tens change on the
    261, the list set and the segment set."""
    B = HERE / base
    chunks, params = _pilot(B, "chunks"), _pilot(B, "params")
    item = {x["ref"]: x for x in chunks + params}
    secs = list_sections(chunks)
    vals = defaultdict(set)
    for v in params:
        vals[section_key(v)].add(v["ref"])

    def shown(top: list[str]) -> set[str]:
        got = set()
        for r in top:
            if r.startswith("section:"):
                k = section_key(item[r[8:]])
                got |= set(secs[k]) | vals[k]
            else:
                got.add(r)
        return got
    for suffix in ("", "_listset", "_segset"):
        a = {r["qid"]: r["top"] for r in map(json.loads, (B / f"search_rrf_fill{suffix}.jsonl").open())}
        b = {r["qid"]: r["top"] for r in map(json.loads, (OUT / f"search_rrf_fill{suffix}.jsonl").open())}
        assert a.keys() == b.keys()
        print(f"search_rrf_fill{suffix}: tens that change {sum(a[q] != b[q] for q in a)} of {len(a)}")
        if suffix:
            continue
        qs = all_questions()
        G = {}
        for q in qs:
            g, _ = gold(q, chunks + params)
            if g:
                G[q["id"]] = g | {r[:-5] for r in g if r.endswith(".card")} | {r + ".card" for r in g if r + ".card" in item}
        ra = {i: bool(shown(a[i]) & g) for i, g in G.items()}
        rb = {i: bool(shown(b[i]) & g) for i, g in G.items()}
        for part in ("dev", "test", "all"):
            ids = [i for i in G if part == "all" or split(i) == part]
            gn = sum(rb[i] and not ra[i] for i in ids)
            ls = sum(ra[i] and not rb[i] for i in ids)
            print(f"  gold in the 10, {part:4} n={len(ids):3}: {base} {100 * sum(ra[i] for i in ids) / len(ids):5.1f}  "
                  f"{OUT.name} {100 * sum(rb[i] for i in ids) / len(ids):5.1f}  (+{gn} -{ls}, p={sign(gn, ls):.3f})")
        print("  gold newly shown:", [i for i in G if rb[i] and not ra[i]])
        print("  gold no longer shown:", [i for i in G if ra[i] and not rb[i]])


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "reembed":
        asyncio.run(reembed_main(sys.argv[2]))
    elif len(sys.argv) > 2 and sys.argv[1] == "compare":
        compare_main(sys.argv[2])
    elif len(sys.argv) > 1 and sys.argv[1] == "fill":
        asyncio.run(fill_main())
    else:
        asyncio.run(main(len(sys.argv) > 1 and sys.argv[1] == "show", sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in QSETS else None))
