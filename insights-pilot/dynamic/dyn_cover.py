"""Dynamic reader, search side: coverage check and one round of remediation (DYNAMIC_RULES.md, "Coverage check").

A model reads the question and the passages the answerer would see, says which parts of the question they cover and,
for a part they do not, asks for one thing: the rest of what a passage's heading holds (expand), or a search in its
own words. Code only carries that out: one round, at most 10 passages, cited passages never leave. No layout rule,
no threshold taken from the documents. Round 2 (owner, 2026-12-29): the model also says which passages no part needs
(only those, named by 2 of 3 asks and cited by none, make room) and which carrier each search is about (that
carrier's passages only; "any" searches all). Round 1's files are named cover, round 2's cover2 (the name argument).

usage: ../.venv/bin/python dyn_cover.py check [base] [name] [dry]   base: fill (default, the fill's 10) or rrf; the 261, the
       list set and the segment set; replies cached in runs_<tag>/cover_<base>[_listset|_segset].jsonl (prompt
       version and a hash of the shown text); writes out_<tag>/search_cover_<base>[_listset|_segset].jsonl
       ../.venv/bin/python dyn_cover.py summary [base] [name]   the read (no answers): acted on, 10s changed, gold in the 10
       PILOT_URL=http://127.0.0.1:4003 ../.venv/bin/python dyn_cover.py answer [base] [name] [dry]   step 2: the changed
       questions answered on step 1's passages (cover) and on their context as it stands (repeat); `answersummary [name]`; name: cover (round 1) or cover2 (default, round 2)
"""

import asyncio
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict

import httpx
import numpy as np

import dyn_search as S
import prompts as P
from dyn_eval import PILOT, all_questions, embed, fixes, head_standing, sign, vectors
from dyn_list import AGREE, ASKS, MODEL, call, keys_json
from paths import HERE, OUT, RUNS

SETS = {"261": ("", None), "ls": ("_listset", "list_questions.jsonl"), "seg": ("_segset", "segment_questions.jsonl")}
LIST_COND = {("pickfirst", "261"): "DYN-pickfirst", ("pickfirst", "ls"): "rrf+pickfirst", ("pickfirst", "seg"): "rrf+seg+pickfirst",
             ("seglist", "261"): "DYN-seg", ("seglist", "seg"): "rrf+seg"}
SHAPED = ("facts-penn_national-p70-q2", "facts-amtrust_bop-p4-q1", "facts-amtrust_bop-p5-q1", "facts-amtrust_bop-p17-q1",
          "amtrust_bop-p17-q2", "old-925c29a57847", "old-47b7c0aa7435")  # PayGo and the six Platinum questions


class Pool:
    """The six pilot guides as assembled: items, heading groups (the reader's section path on one page, passages that
    are not grid rows, page order), value cards by group, and rrf over slots (a row and its card one slot)."""

    async def build(self):
        d = {g: json.loads((OUT / f"{g}.json").read_text()) for g in PILOT}
        self.chunks = [c for g in PILOT for c in d[g]["chunks"]]
        self.params = [v for g in PILOT for v in d[g]["params"]]
        C = await vectors("pilot_chunks", [c["text"] for c in self.chunks])
        V = await vectors("pilot_params", [v["text"] for v in self.params])
        items = self.chunks + self.params
        self.item = {x["ref"]: x for x in items}
        self.M = np.vstack([C, V])
        slot_of, self.slots = {}, []
        for i, it in enumerate(items):
            key = it["ref"][:-5] if it["ref"].endswith(".card") else it["ref"]
            if key not in slot_of:
                slot_of[key] = len(self.slots)
                self.slots.append({"key": key, "members": []})
            self.slots[slot_of[key]]["members"].append(i)
        for s in self.slots:
            shown = next((m for m in s["members"] if items[m]["ref"].endswith(".card")), s["members"][0])
            s["ref"] = items[shown]["ref"]
        self.item_slot = np.empty(len(items), dtype=np.int64)
        for j, s in enumerate(self.slots):
            for m in s["members"]:
                self.item_slot[m] = j
        self.bm = S.BM25([self.item[s["ref"]]["text"] for s in self.slots])
        self.carriers = sorted({x["carrier"] for x in items})  # the pool's own carrier fields
        self.slot_carrier = np.array([self.item[s["ref"]]["carrier"] for s in self.slots])
        self.groups, self.vals = defaultdict(list), defaultdict(set)
        for c in self.chunks:
            if c["kind"] != "table_row" and c.get("section_path"):
                self.groups[S.section_key(c)].append(c["ref"])
        for v in self.params:
            if v.get("kind") == "value" and v.get("section_path"):
                self.vals[S.section_key(v)].add(v["ref"])
        return self

    def ranked(self, text: str, qv: np.ndarray, carrier: str | None = None) -> list[str]:
        """rrf over every slot; with a carrier, only that carrier's slots are returned (ranks as over all)."""
        dense = np.full(len(self.slots), -np.inf, dtype=np.float32)
        np.maximum.at(dense, self.item_slot, self.M @ qv)
        fused = 1 / (S.RRF_K + S.ranks(dense)) + 1 / (S.RRF_K + S.ranks(self.bm.scores(text)))
        order = np.argsort(-fused, kind="stable")
        if carrier:
            order = [i for i in order if self.slot_carrier[i] == carrier]
        return [self.slots[i]["ref"] for i in order]

    def whole(self, r: str) -> tuple | None:
        """The heading group a "section:" or "expand:" passage shows whole."""
        return S.section_key(self.item[r.split(":", 1)[1]]) if r.startswith(("section:", "expand:")) else None

    def text(self, r: str) -> str:
        k = self.whole(r)
        return S.section_text(k, self.groups, self.item) if k else self.item[r]["text"]

    def covers(self, top: list[str]) -> set[str]:
        """Every item a list of shown refs puts in front of the answerer (a whole heading: its passages and cards)."""
        got = set()
        for r in top:
            k = self.whole(r)
            if k:
                got |= set(self.groups[k]) | self.vals[k]
            elif r.split(":")[0] in PILOT:
                got.add(r)
        return got


def slot_key(r: str) -> str:
    return r[:-5] if r.endswith(".card") else r


def contexts(base: str) -> dict[str, list[tuple[dict, list[str], list[str], list[str]]]]:
    """Per set: (question, list refs, list texts, the 10) as they stand; the 10 is the base's (fill or rrf)."""
    st = head_standing()
    lp = {}
    for fn in ("pick_passages.jsonl", "seg_passages.jsonl"):
        for r in map(json.loads, (OUT / fn).open()):
            lp[(r["cond"], r["qid"])] = r["text"]
    v11 = {r["qid"]: r["text"] for r in map(json.loads, (OUT / "v11_passages.jsonl").open())}
    fx = fixes()
    fixed = lambda q: {**q, "answer": fx[q["id"]]["answer"], "evidence": fx[q["id"]].get("evidence") or q["evidence"]} if q["id"] in fx else q
    is_list = lambda x: x.split(":")[0] not in PILOT and not x.startswith("section:")
    out = {}
    for w, (suffix, qfile) in SETS.items():
        qs = all_questions() if qfile is None else [fixed(json.loads(l)) for l in (HERE.parent / "questions" / qfile).open()]
        ten = {r["qid"]: r["top"] for r in map(json.loads, (OUT / f"search_rrf{'_fill' if base == 'fill' else ''}{suffix}.jsonl").open())}
        rows = []
        for q in qs:
            r = st[w][q["id"]]
            lists = [x for x in r["top"] if is_list(x)]
            if base == "fill" and [x for x in r["top"] if not is_list(x)] != ten[q["id"]]:
                raise SystemExit(f"{w} {q['id']}: the standing 10 is not the fill's 10")
            texts = []
            for x in lists:
                kind = x.split(":")[0]
                t = v11.get(q["id"]) if kind == "list" else lp.get((LIST_COND.get((kind, w)), q["id"]))
                if t is None:
                    raise SystemExit(f"{w} {q['id']}: list passage {x} not on file")
                texts.append(t)
            rows.append((q, lists, texts, ten[q["id"]]))
        out[w] = rows
    return out


def numbered(texts: list[str]) -> str:
    return "\n\n".join(f"[{i + 1}] {t}" for i, t in enumerate(texts))  # as the answerer sees them (dyn_eval.one)


def parse(text: str, n: int, carriers: list[str] | None = None) -> dict:
    """One ask's parts, checked: status, cited passage numbers (1..n), and an action that can be carried out (a search
    carries its carrier when it names one from the list, else None = any); and the passages it says no part needs."""
    got = keys_json(text)
    raw = got.get("parts")
    if not isinstance(raw, list):
        return {"error": "no parts", "text": text[:300]}
    parts = []
    for p in raw:
        if not isinstance(p, dict):
            continue
        num = lambda x: int(x) if isinstance(x, (int, float)) or (isinstance(x, str) and x.strip().isdigit()) else None
        cited = sorted({k for k in (num(x) for x in p.get("passages") or []) if k and 1 <= k <= n})
        status = p.get("status") if p.get("status") in ("covered", "partly", "missing") else None
        action, ex, srch = p.get("action"), num(p.get("expand")), (p.get("search") or "").strip()
        act = None
        if status in ("partly", "missing"):
            if action == "expand" and ex and 1 <= ex <= n:
                act = ["expand", ex]
            elif action == "search" and srch:
                car = p.get("carrier")
                act = ["search", srch, car if carriers and car in carriers else None]
        parts.append({"part": str(p.get("part") or "")[:300], "status": status, "passages": cited, "act": act})
    nn = got.get("not_needed")
    out = {"parts": parts}
    if isinstance(nn, list):
        out["not_needed"] = sorted({k for k in (int(x) if isinstance(x, (int, float)) or (isinstance(x, str) and x.strip().isdigit()) else None
                                                 for x in nn) if k and 1 <= k <= n})
    return out


async def ask_all(jobs: list[tuple[str, str, str]], cache_f, dry: bool, carriers: list[str] | None = None) -> dict[str, dict]:
    """jobs: (qid, prompt, n). Each asked ASKS times; a reply is reused when the prompt version and shown text are
    today's."""
    ver = P.version("coverage")
    cache = {}
    if cache_f.exists():
        cache = {r["qid"]: r for r in map(json.loads, cache_f.open()) if r["version"] == ver}
    h = lambda s: hashlib.sha256(s.encode()).hexdigest()[:16]
    todo = [j for j in jobs if not (j[0] in cache and cache[j[0]]["shown"] == h(j[1]))]
    print(f"{cache_f.name}: {len(jobs)} questions, {len(todo)} to ask ({len(todo) * ASKS} calls), "
          f"prompts {sum(len(p) for _, p, _ in todo) * ASKS} characters")
    if dry:
        return {}
    sem = asyncio.Semaphore(10)

    async def one(client, qid, prompt, n):
        async def ask():
            async with sem:
                try:
                    r = await call(client, MODEL, [{"role": "user", "content": prompt}], 4000)
                    return parse(r["text"], n, carriers)
                except Exception as e:  # a failed ask counts as no vote
                    return {"error": str(e)[:200]}
        asks = await asyncio.gather(*(ask() for _ in range(ASKS)))
        return {"qid": qid, "version": ver, "shown": h(prompt), "asks": asks}
    async with httpx.AsyncClient() as client:
        got = await asyncio.gather(*(one(client, *j) for j in todo))
    allr = {**cache, **{r["qid"]: r for r in got}}
    RUNS.mkdir(exist_ok=True)
    cache_f.write_text("".join(json.dumps(allr[j[0]], ensure_ascii=False) + "\n" for j in jobs))
    print(f"  failed asks (no vote): {sum('error' in a for r in got for a in r['asks'])}")
    return {j[0]: allr[j[0]] for j in jobs}


async def remedy(pool: Pool, nlist: int, ten: list[str], asks: list[dict], qcache: dict, round2: bool = True) -> dict:
    """Carry out what the agreeing asks give (DYNAMIC_RULES.md): expansions in place, then searches into the slots no
    ask cites, from the bottom up, taking turns."""
    ok = [a for a in asks if "parts" in a]
    acting = [a for a in ok if any(p["act"] for p in a["parts"])]
    kept = {k for a in ok for p in a["parts"] for k in p["passages"]}
    row = {"acted": len(acting) >= AGREE, "acting": len(acting), "parts": [len(a["parts"]) for a in ok], "noop": [],
           "expand": [], "searches": [], "added": [], "replaced": []}
    top = list(ten)
    if not row["acted"]:
        row["top"] = top
        return row
    drop = Counter(k for a in ok for k in a.get("not_needed", []))
    exps, seen, searches = [], set(), []
    for a in acting:
        for p in a["parts"]:
            if not p["act"]:
                continue
            if p["act"][0] == "expand":
                if p["act"][1] not in exps:
                    exps.append(p["act"][1])
            else:
                key = (re.sub(r"\s+", " ", p["act"][1].lower()).strip(), p["act"][2] if len(p["act"]) > 2 else None)
                if key not in seen:
                    seen.add(key)
                    searches.append((p["act"][1], key[1]))
    fixed_pos = set()
    for n in exps:
        j = n - nlist - 1
        if j < 0:
            row["noop"].append("list passage")
            continue
        r = top[j]
        if r is None or pool.whole(r):
            row["noop"].append("already whole" if r else "inside an expansion")
            continue
        it = pool.item[r]
        k = S.section_key(it)
        if it["kind"] == "table_row" or it.get("kind") == "row_card" or r.endswith(".card"):
            row["noop"].append("grid row")
            continue
        if not k[2] or not pool.groups.get(k) or set(pool.groups[k]) <= {r}:
            row["noop"].append("nothing more under its heading")
            continue
        if any(x and pool.whole(x) == k for x in top):
            row["noop"].append("already whole")
            continue
        top[j] = f"expand:{r}"
        fixed_pos.add(j)
        for i, x in enumerate(top):
            if i != j and x and not pool.whole(x) and (x in pool.groups[k] or x in pool.vals[k]):
                top[i] = None  # shown inside the expansion
        row["expand"].append(r)
    # round 2: a passage leaves only when 2 of 3 asks call it not needed and none cites it (no list = none named)
    free = [i for i in range(len(top) - 1, -1, -1)
            if i not in fixed_pos and (top[i] is None or (i + nlist + 1 not in kept and (not round2 or drop[i + nlist + 1] >= AGREE)))]
    if searches and free:
        shown = {slot_key(x) for x in top if x and not pool.whole(x)} | {slot_key(x) for x in pool.covers([x for x in top if x])}
        lists = []
        for s, car in searches:
            if s not in qcache:
                qcache[s] = (await embed([s]))[0]
            qv = qcache[s] / np.linalg.norm(qcache[s])
            lists.append(iter(pool.ranked(s, qv, car)))
            row["searches"].append([s, car] if car else s)
        t = 0
        for i in free:
            got = None
            for _ in range(len(lists)):
                it_ = lists[t % len(lists)]
                t += 1
                for c in it_:
                    if slot_key(c) not in shown:
                        got = c
                        break
                if got:
                    break
            if not got:
                break
            if top[i] is not None:
                row["replaced"].append(top[i])
            top[i] = got
            shown.add(slot_key(got))
            row["added"].append(got)
    row["top"] = [x for x in top if x]
    return row


async def check(base: str = "fill", dry: bool = False, name: str = "cover2") -> None:
    pool = await Pool().build()
    ctx = contexts(base)
    qcache: dict[str, np.ndarray] = {}
    for w, rows in ctx.items():
        suffix = SETS[w][0]
        jobs, meta = [], {}
        for q, lists, ltexts, ten in rows:
            texts = ltexts + [pool.text(r) for r in ten]
            jobs.append((q["id"], P.fill("coverage", question=q["question"], passages=numbered(texts),
                                         carriers=json.dumps(pool.carriers, ensure_ascii=False)), len(texts)))
            meta[q["id"]] = (len(lists), lists, ten)
        replies = await ask_all(jobs, RUNS / f"{name}_{base}{suffix}.jsonl", dry, pool.carriers)
        if dry:
            continue
        out = []
        for qid, (nlist, lists, ten) in meta.items():
            r = await remedy(pool, nlist, ten, replies[qid]["asks"], qcache, round2=name != "cover")
            out.append({"qid": qid, "lists": lists, "base": ten, **r})
        (OUT / f"search_{name}_{base}{suffix}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
        print(f"  {w}: acted on {sum(r['acted'] for r in out)}, 10 changed {sum(r['top'] != r['base'] for r in out)}")
    if not dry:
        summary(base, pool, name)


def summary(base: str = "fill", pool: Pool | None = None, name: str = "cover2") -> None:
    pool = pool or asyncio.run(Pool().build())
    qs = {q["id"]: q for q in all_questions()}
    st = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / "t0_DYN-fill.jsonl").open())}
    for w, (suffix, _) in SETS.items():
        rows = {r["qid"]: r for r in map(json.loads, (OUT / f"search_{name}_{base}{suffix}.jsonl").open())}
        acted = [i for i, r in rows.items() if r["acted"]]
        multi = sum(Counter(r["parts"]).most_common(1)[0][0] > 1 for r in rows.values() if r["parts"])
        print(f"{w} ({len(rows)}): acted on {len(acted)}; 10 changed {sum(r['top'] != r['base'] for r in rows.values())}; "
              f"questions most asks split into 2+ parts {multi}; expansions {sum(len(r['expand']) for r in rows.values())}, "
              f"no-ops {dict(Counter(x for r in rows.values() for x in r['noop']))}; searches {sum(len(r['searches']) for r in rows.values())}, "
              f"passages added {sum(len(r['added']) for r in rows.values())} (replacing {sum(len(r['replaced']) for r in rows.values())})")
        if w != "261":
            continue
        G = {}
        for i, q in qs.items():
            g, _ = S.gold(q, pool.chunks + pool.params)
            if g:
                G[i] = g | {r[:-5] for r in g if r.endswith(".card")} | {r + ".card" for r in g if r + ".card" in pool.item}
        a = {i: bool(pool.covers(rows[i]["base"]) & g) for i, g in G.items()}
        b = {i: bool(pool.covers(rows[i]["top"]) & g) for i, g in G.items()}
        for part in ("dev", "test", "all"):
            ids = [i for i in G if part == "all" or S.split(i) == part]
            gn = sum(b[i] and not a[i] for i in ids)
            ls = sum(a[i] and not b[i] for i in ids)
            print(f"  gold in the 10, {part:4} n={len(ids):3}: {base} {100 * sum(a[i] for i in ids) / len(ids):5.1f}  "
                  f"cover {100 * sum(b[i] for i in ids) / len(ids):5.1f}  (+{gn} -{ls}, p={sign(gn, ls):.3f})")
        hidden = [i for i in G if st[i] != "correct" and not a[i]]
        print(f"  not right, evidence not shown ({len(hidden)}): " + ", ".join(
            f"{i} {'acted' if rows[i]['acted'] else 'not acted'}, {'now shown' if b[i] else 'still not shown'}" for i in sorted(hidden)))
        fa = [i for i in acted if i in G and a[i]]
        print(f"  acted on with the evidence already shown: {len(fa)}; evidence no longer shown after: {sum(not b[i] for i in fa)} "
              f"{[i for i in fa if not b[i]]}")
        print(f"  acted on by verdict as it stands: {dict(Counter(st[i] for i in acted))}; not acted on: "
              f"{dict(Counter(st[i] for i in rows if not rows[i]['acted']))}")
        for i in SHAPED:
            r = rows[i]
            print(f"  shaped {i:30} {st[i]:8} acted {r['acted']} ({r['acting']}/3) expand {r['expand']} searches {r['searches'][:3]} "
                  f"added {r['added'][:6]}")
        nogold = [i for i in qs if i not in G and st[i] != "correct"]
        print(f"  not right, no gold passage found ({len(nogold)}): " + ", ".join(f"{i} acted {rows[i]['acted']}" for i in nogold))


async def answer(base: str = "fill", dry: bool = False, name: str = "cover2") -> None:
    """Step 2 (DYNAMIC_RULES.md, "Coverage check, step 2"): every question whose passages step 1 changed, answered
    and judged at temperature 0 twice: cover (its list passage, then step 1's passages) and repeat (its context as it
    stands). Every other question keeps its answer as it stands. Round 2: a repeat made in round 1 for the same
    question and the same context is reused (same input), not asked again."""
    import httpx as _h
    from dyn_eval import ANSWER_PROMPT, one
    pool = await Pool().build()
    ctx = contexts(base)
    st = head_standing()
    pl, jobs = {}, []
    for w, (suffix, _) in SETS.items():
        C = {r["qid"]: r for r in map(json.loads, (OUT / f"search_{name}_{base}{suffix}.jsonl").open())}
        for q, lists, ltexts, ten in ctx[w]:
            r = C[q["id"]]
            if r["top"] == r["base"]:
                continue
            if r["base"] != ten or r["lists"] != lists:
                raise SystemExit(f"{w} {q['id']}: step 1's base is not the context as it stands")
            for x, t in zip(lists, ltexts):
                pl[x] = t
            for x in r["base"] + r["top"]:
                pl[x] = pool.text(x)
            s = st[w][q["id"]]
            meta = {k: s[k] for k in ("qid", "set", "guide", "topic", "filter", "list") if k in s}
            for cond, top in (("cover", r["top"]), ("repeat", r["base"])):
                jobs.append((w, q, {**meta, "cond": cond, "standing": s["cond"], "temperature": 0, "top": lists + top}))
    old = {}  # round 1's repeats: same question, same context
    if name != "cover":
        for r in map(json.loads, (OUT / "t0_DYN-cover_repeat.jsonl").open()):
            old[("261", r["qid"])] = {**r, "cond": "repeat"}
        for r in map(json.loads, (OUT / "t0_listset_cover.jsonl").open()):
            if r["cond"] == "repeat":
                old[("ls", r["qid"])] = r
    reuse = {(w, b["qid"]): old[(w, b["qid"])] for w, _, b in jobs
             if b["cond"] == "repeat" and (w, b["qid"]) in old and old[(w, b["qid"])]["top"] == b["top"]}
    jobs_new = [(w, q, b) for w, q, b in jobs if not (b["cond"] == "repeat" and (w, b["qid"]) in reuse)]
    est = sum(len(ANSWER_PROMPT.format(question=q["question"], passages="\n\n".join(pl[x] for x in b["top"]))) for _, q, b in jobs_new)
    print(f"answers to give: {Counter((w, b['cond']) for w, _, b in jobs_new)}; repeats reused from round 1: {len(reuse)}; "
          f"answer prompts {est} characters (~{est // 4} tokens)")
    if dry:
        return
    sem = asyncio.Semaphore(10)
    async with _h.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pl, temperature=0) for _, q, b in jobs_new))
    got = {(w, b["qid"], b["cond"]): r for (w, _, b), r in zip(jobs_new, res)}
    for (w, i), r in reuse.items():
        got[(w, i, "repeat")] = {**r, "reused": "round 1"}
    wr = lambda f, rs: (OUT / f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    wr(f"t0_DYN-{name}.jsonl", [{**got[("261", i, "cover")], "cond": f"DYN-{name}"} if ("261", i, "cover") in got else {**r, "cond": f"DYN-{name}"}
                                for i, r in st["261"].items()])
    wr(f"t0_DYN-{name}_repeat.jsonl", [{**r, "cond": "DYN-repeat"} for (w, i, c), r in got.items() if w == "261" and c == "repeat"])
    wr(f"t0_listset_{name}.jsonl", [r for (w, _, _), r in got.items() if w == "ls"])
    wr(f"{name}_passages.jsonl", [{"qid": b["qid"], "set": w, "cond": b["cond"], "top": b["top"]} for w, _, b in jobs])
    print(f"errors: {sum(r['verdict'] == 'error' for r in res)}")
    answer_summary(name)


def answer_summary(name: str = "cover2") -> None:
    """Step 2's read (DYNAMIC_RULES.md): the changed questions as they stand, repeat and cover; the seven the idea came
    from apart; the recorded criteria; then searchsummary's comparison and G6 for the 261, and the list set."""
    from dyn_eval import FILL_BATCHES, search_summary, standing_rule
    st = head_standing()
    cnt = lambda V, ids: "/".join(str([V[i] for i in ids].count(x)) for x in ("correct", "partial", "wrong"))
    pm = lambda a, b, ids: (sum(a[i] == "correct" and b[i] != "correct" for i in ids), sum(a[i] != "correct" and b[i] == "correct" for i in ids))
    S0 = {i: r["verdict"] for i, r in st["261"].items()}
    cov = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{name}.jsonl").open())}
    rep = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{name}_repeat.jsonl").open())}
    Cv = {i: r["verdict"] for i, r in cov.items()}
    Rv = {i: r["verdict"] for i, r in rep.items()}
    changed = sorted(rep)
    print(f"261 right/partial/wrong: as it stands {cnt(S0, list(S0))}  cover {cnt(Cv, list(S0))}; errors "
          f"{sum(v == 'error' for v in Cv.values()) + sum(v == 'error' for v in Rv.values())}")
    other = [i for i in changed if i not in SHAPED]
    for label, ids in (("changed", changed), ("the seven", [i for i in changed if i in SHAPED]), ("other", other)):
        g, l = pm(Cv, S0, ids)
        rg, rl = pm(Rv, S0, ids)
        cg, cl = pm(Cv, Rv, ids)
        print(f"  {label:9} n={len(ids):2}  as it stands {cnt(S0, ids)}  repeat {cnt(Rv, ids)}  cover {cnt(Cv, ids)}  "
              f"cover vs stands +{g} -{l}; repeat vs stands +{rg} -{rl}; cover vs repeat +{cg} -{cl} p={sign(cg, cl):.3f}")
    for i in changed:
        if len({S0[i], Rv[i], Cv[i]}) > 1:
            print(f"    {i:36} {'seven ' if i in SHAPED else ''}stands {S0[i]:8} repeat {Rv[i]:8} cover {Cv[i]:8} "
                  f"{(cov[i].get('reason') or '')[:110]}")
    g, l = pm(Cv, S0, other)
    flips = sum((Rv[i] == "correct") != (S0[i] == "correct") for i in other)
    w_now, w_new = list(S0.values()).count("wrong"), list(Cv.values()).count("wrong")
    search_summary(name, FILL_BATCHES)
    fx = fixes()
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open())}
    rule = lambda r: "correct" if r["verdict"] in ("partial", "wrong") and standing_rule(
        qs[r["qid"]], (fx.get(r["qid"]) or qs[r["qid"]])["answer"], r.get("answer") or "") else r["verdict"]
    L0 = {i: rule(r) for i, r in st["ls"].items()}
    LN = {(r["qid"], r["cond"]): rule(r) for r in map(json.loads, (OUT / f"t0_listset_{name}.jsonl").open())}
    lids = sorted({i for i, _ in LN})
    Lc = {**L0, **{i: LN[(i, "cover")] for i in lids}}
    Lr = {i: LN[(i, "repeat")] for i in lids}
    lg, ll = pm(Lc, L0, lids)
    print(f"list set (42): as it stands {cnt(L0, list(L0))}  cover {cnt(Lc, list(L0))}; changed {len(lids)}: "
          f"as it stands {cnt(L0, lids)} repeat {cnt(Lr, lids)} cover {cnt(Lc, lids)}; cover vs stands +{lg} -{ll}")
    for i in lids:
        print(f"    {i:26} stands {L0[i]:8} repeat {Lr[i]:8} cover {Lc[i]:8}")
    n = len(S0)
    g6 = 100 * list(Cv.values()).count("correct") / n >= 66.0 and 100 * w_new / n <= 11.0
    print(f"criteria: other {len(other)}: right gained - lost {g - l} vs repeat flips {flips} -> {'met' if g - l > flips else 'NOT met'}; "
          f"261 wrong {w_now} -> {w_new} -> {'met' if w_new <= w_now else 'NOT met'}; G6 {'met' if g6 else 'NOT met'}; "
          f"list set right lost {ll} -> {'met' if ll == 0 else 'NOT met'}")


if __name__ == "__main__":
    step = sys.argv[1]
    base = next((x for x in sys.argv[2:] if x in ("fill", "rrf")), "fill")
    name = next((x for x in sys.argv[2:] if x.startswith("cover")), "cover2")
    if step == "check":
        asyncio.run(check(base, dry="dry" in sys.argv[2:], name=name))
    elif step == "summary":
        summary(base, name=name)
    elif step == "answer":
        asyncio.run(answer(base, dry="dry" in sys.argv[2:], name=name))
    elif step == "answersummary":
        answer_summary(name)
