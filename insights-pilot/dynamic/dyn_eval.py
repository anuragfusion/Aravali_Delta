"""Dynamic reader, evaluation (DYNAMIC_RULES.md).

  Where the answers live: every answer record and re-judged layer is in out_v11/ (T, PFh, DYN, fill, pick, list and
  segment sets, and the v13 and v14 layers). Run these commands under DYN_TAG=v11 (paths.py defaults to v14 since
  2026-12-30) and name a later reading's folder as a variant (v14: `DYN_TAG=v11 dyn_eval.py answer_head out_v14 v14
  v13`); answer_unseen and unseensummary run under the reading's own tag (v14: out_v14/t0_unseen_v14.jsonl).
  Default since 2026-12-30 (owner, "yes make v14 the default"; v13 before it the same day): the 261's answers as they
  stand are t0_DYN-v14 (t0_DYN-v13 with the 43 questions whose shown text v14 changed answered again); list set and
  segment set: t0_listset_v14 / t0_segset_v14 over v13's (1 and 2 answered again). head_standing and answer_head take
  v11 as their base (t0_DYN-fill, out_v11's search and texts) unless given one: `answer_head <variant> <name> v14`
  compares against v14 (t0_DYN-v14, out_v14's search and texts).

  t0         the answer test at temperature 0 for T, PFh and DYN on their stored contexts (t0 all | T | PFh | DYN |
             DYN_repeat); t0summary prints the comparison, G6 and the repeat check
  rejudge    T, PFh and the first v3 run judged again on the questions whose reference was corrected
  answer_search <variant>  the answer test at temperature 0 on a search variant's 10 passages (dyn_search.py),
             v10's reading unchanged; writes t0_DYN-<variant>.jsonl and compares with v10 as re-judged
             (`searchsummary <variant>` prints the comparison again)
  answer_list  the filtered list (dyn_list.py; run `dyn_list.py keys` first): questions read as list questions get
             the list passage before the merged search's 10 and are answered and judged again at temperature 0; every
             other question keeps its merged-search answer (same passages). Writes t0_DYN-list.jsonl
  answer_listset  the list question set (questions/list_questions.jsonl, test-only, from the truth grids; run
             `dyn_search.py listset` and `dyn_list.py keys listset` first): each question answered and judged at
             temperature 0 with the merged search's 10 passages (rrf) and with the list passage before them
             (rrf+list; a question with no list keeps its rrf answer). Writes t0_listset.jsonl
  rejudge_listset <batch>  the list set's answers judged again on one batch of corrected references
             (`listsetsummary <batch>` applies them)
  answer_listset_empty [name]  the rrf+list answers whose list matched no row, answered again with today's
             empty-list note; writes t0_listset_<name>.jsonl (default note2); `listsetsummary <batch> <name>` applies them
  answer_own [name] [base]  after `dyn_list.py keys` and `keys listset` with the own_levels prompt (the keys before kept as
             question_keys*.before_<name>.jsonl): the questions whose list passage changed answered again (default own); base: the
             run whose answers stand before (e.g. own2 on own); a 4th argument, path, when the base's list lines had
             the earlier carrier › page › section › name style
  answer_reread [name] [old] [base] [dry]  v11: questions whose shown context (list passage and the merged search's
             10, as text) differs between <old>'s outputs and this run's are answered again (default v11 v10 sep); dry
             counts only. Run under DYN_TAG=<name> after assemble, `dyn_search.py` and `dyn_search.py listset`
  rejudge_listset_now <batch> [layer...]  the list set's answers as they stand now, for the questions corrected in
             <batch>, judged again (default layers rejudged_list-10 v11 ns cut-1 seg cut-2 pick); overlay t0_listset_<batch>.jsonl
  rejudge_ns [batch] [name]  every answer as it stands that opens with "Not stated" and goes on (all conditions)
             judged again with prompts/judge.txt (default ns v11)
  answer_seg [name] [dry]  the segment key (DYNAMIC_RULES.md, "Segment key"; run `dyn_search.py segset`, `dyn_list.py keys
             segset` before the prompt change, keep the key caches as *.before_seg.jsonl, then ask all keys again):
             the segment set on rrf, rrf+list (keys before) and rrf+seg (keys now); the 261 and list-set questions
             whose list passage changed answered again (default seg); `segsummary [name]` prints the segment set
  answer_pick [name] [dry]  row pick (DYNAMIC_RULES.md, "Row pick"; run `dyn_list.py pick` first): the list set, the
             261 and the segment set, each question whose list has rows answered with two passages from the picks
             (pick: only the rows judged to fit; pickfirst: those first, then the rest), the rest as they stand;
             `picksummary [name] [later list-set batches]` prints all three sets and the picks against the list set's
             references. Default since 2026-12-23 (owner, "continue"): pickfirst, i.e. rrf+pickfirst (list set),
             rrf+seg+pickfirst (segment set), t0_DYN-pickfirst (261, until the section fill)
  answer_fill [name] [dry]  section fill (DYNAMIC_RULES.md, "Section fill"; run `dyn_search.py fill` first): the 261
             questions whose 10 passages change answered again (pickfirst list kept), the rest as they stand; writes
             t0_DYN-<name>.jsonl (default fill); `fillsummary [name]` prints it against DYN-pickfirst as it stands.
             Default since 2026-12-28 (owner, "yes make the section fill the default"): the 261's answers as they
             stand are t0_DYN-fill (every verdict as re-judged through sort-10 already in it); a later reference
             batch re-judges them with `rejudge_t0 <batch> fill`. List set and segment set: no change (fill moves none)
  answer_head [variant] [name] [base] [dry]  full heading path (DYNAMIC_RULES.md, "Full heading path"; assemble the variant
             folder, `dyn_search.py reembed` and its search first): the 261, list-set and segment-set questions whose
             shown text changes answered again with <variant>'s 10 (default out_v11h head); `headsummary [name]`
  answer_unseen [name] [dry]  list questions on unseen grids, EMC and Chubb (DYNAMIC_RULES.md; questions/list_unseen.jsonl,
             from the truth-grid drafts; run `dyn_search.py unseenset`, `dyn_search.py fill`, `dyn_list.py keys unseenset`,
             `dyn_list.py pick unseenset` first): fill and fill+pickfirst, temperature 0; `unseensummary [name]`
  rejudge_t0 <batch> [variant...]  the t0 answers of T, PFh and DYN (and of DYN-<variant>) judged again (temperature 0) on one batch of corrected
             references; `t0summary <batch>` applies those verdicts
  answer     G6: the pilot's 261 questions, pool = the six pilot guides, dense top 5 chunks + top 5 parameter
             cards, answered by Sonnet 4.6 and judged by Kimi K2.5 exactly as in the pilot (run with
             PILOT_URL=http://127.0.0.1:4003). Writes out/answers.jsonl and prints the summary.
  types      reported: each guide's parameter names placed on the pilot's 9 fixed fact types (prompt file
             param_types.txt). Writes out/param_types.json.
  showcase   filtered search over the 12 guides, dev today vs new, for a few questions read into keys the way
             the console would. Writes out/showcase.md.
"""

import asyncio
import html
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from math import comb

import httpx
import numpy as np

from paths import HERE, OUT, TAG

sys.path.insert(0, str(HERE.parent))
from answer import ANSWER_PROMPT, ANSWERER, JUDGE  # noqa: E402
from reader import call, parse_json  # noqa: E402
from retrieve import embed, load_questions  # noqa: E402

import prompts as P  # noqa: E402


def judge_text(question: str, reference: str, evidence: str, candidate: str | None) -> str:
    """The judge's prompt: prompts/judge.txt, the pilot's judge prompt word for word plus one sentence on answers that
    open with "Not stated in the passages." (owner, 2026-12-22). Every judgement here uses it."""
    return P.fill("judge", question=question, reference=reference, evidence=evidence, candidate=candidate)


async def one(client, sem, q: dict, row: dict, pool: dict[str, str], temperature: float | None = None) -> dict:
    """The pilot's answer step (answer.one), unchanged but for the judge prompt, which is judge_text."""
    passages = "\n\n".join(f"[{i + 1}] {pool[ref]}" for i, ref in enumerate(row["top"]))
    ref = q.get("answer") or f'The page says: "{q["evidence"]}"'
    async with sem:
        try:
            a = await call(client, ANSWERER, [{"role": "user", "content": ANSWER_PROMPT.format(question=q["question"], passages=passages)}], 1500, temperature)
            cand = a["text"].strip()
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], ref, q["evidence"], cand)}], 2000, temperature)
            v = parse_json(j["text"])
            return {**row, "answer": cand, "verdict": v.get("verdict"), "reason": v.get("reason")}
        except Exception as e:
            return {**row, "answer": None, "verdict": "error", "reason": str(e)[:200]}

GUIDES = json.loads((HERE / "guides.json").read_text())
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
async def answer(temperature: float | None = None) -> None:
    """temperature 0 (v8: `answer t0`) answers and judges at temperature 0 and also writes t0_DYN.jsonl."""
    d = docs(PILOT)
    chunks = [c for g in PILOT for c in d[g]["chunks"]]
    params = [v for g in PILOT for v in d[g]["params"]]
    C = await vectors("pilot_chunks", [c["text"] for c in chunks])
    V = await vectors("pilot_params", [v["text"] for v in params])
    qs = all_questions()
    qv = await embed([q["question"] for q in qs])
    pool = {**{c["ref"]: c["text"] for c in chunks}, **{v["ref"]: v["text"] for v in params}}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        rows = await asyncio.gather(*(
            one(client, sem, q, {"qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"), "cond": "DYN",
                                 "top": [chunks[i]["ref"] for i in top(C, v, 5)] + [params[i]["ref"] for i in top(V, v, 5)]}
                | ({"temperature": temperature} if temperature is not None else {}), pool, temperature=temperature)
            for q, v in zip(qs, qv)))
    (OUT / "answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    if temperature == 0:
        (OUT / "t0_DYN.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    summarize(rows)


async def answer_search(variant: str) -> None:
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    shown = {r["qid"]: r["top"] for r in map(json.loads, (OUT / f"search_{variant}.jsonl").open())}
    cond = f"DYN-{variant}"
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        rows = await asyncio.gather(*(
            one(client, sem, q, {"qid": q["id"], "set": q["set"], "guide": q["guide"], "topic": q.get("topic"), "cond": cond,
                                 "top": shown[q["id"]], "temperature": 0}, pool, temperature=0)
            for q in all_questions()))
    (OUT / f"t0_{cond}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    search_summary(variant)


async def answer_list() -> None:
    import dyn_list as L
    from paths import RUNS
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    keys = {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / "question_keys.jsonl").open())}
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    qs = all_questions()
    Q = await vectors("questions", [q["question"] for q in qs])
    before = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN-rrf.jsonl").open())}
    todo, out = [], []
    for q, qv in zip(qs, Q):
        found = L.filtered(rows, keys[q["id"]])
        if found is None:
            out.append({**before[q["id"]], "cond": "DYN-list", "list": None})
            continue
        sims = np.array([R[at[r["ref"]]] @ qv for r, _ in found])
        ref = f"list:{q['id']}"
        pool[ref] = L.passage(found, keys[q["id"]], np.argsort(-sims) if len(found) else None)
        todo.append({**{k: before[q["id"]][k] for k in ("qid", "set", "guide", "topic")}, "cond": "DYN-list", "temperature": 0,
                     "top": [ref] + before[q["id"]]["top"], "list": {"keys": keys[q["id"]], "rows": len(found)}})
    print(f"list passage for {len(todo)} questions; {len(out)} keep their merged-search answers")
    by_id = {q["id"]: q for q in qs}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        out += await asyncio.gather(*(one(client, sem, by_id[b["qid"]], b, pool, temperature=0) for b in todo))
    (OUT / "t0_DYN-list.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    (OUT / "list_passages.jsonl").write_text("".join(json.dumps({"qid": b["qid"], "text": pool[b["top"][0]]}, ensure_ascii=False) + "\n" for b in todo))
    search_summary("list")
    rrf = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / "t0_DYN-rrf.jsonl").open())}
    for b in sorted(todo, key=lambda b: b["qid"]):
        r = next(x for x in out if x["qid"] == b["qid"])
        print(f"  {b['qid']:34} rows {b['list']['rows']:4}  merged search {rrf[b['qid']]:12} -> list {r['verdict']}")


async def listset_build() -> tuple[list[dict], dict, list[dict], list[dict]]:
    """The list set's questions, passage pool and rows to answer: rrf (the merged search's 10) and rrf+list (the
    filtered list passage before them, for the questions whose keys give a list)."""
    import dyn_list as L
    from paths import RUNS
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    qs = [json.loads(l) for l in (HERE.parent / "questions/list_questions.jsonl").open()]
    keys = {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / "question_keys_listset.jsonl").open())}
    shown = {r["qid"]: r["top"] for r in map(json.loads, (OUT / "search_rrf_listset.jsonl").open())}
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    Q = await vectors("list_questions", [q["question"] for q in qs])
    base, extra = [], []
    for q, qv in zip(qs, Q):
        b = {"qid": q["id"], "set": "list", "guide": q["guide"], "topic": "list", "temperature": 0, "filter": q["filter"]}
        base.append({**b, "cond": "rrf", "top": shown[q["id"]]})
        found = L.filtered(rows, keys[q["id"]])
        if found is not None:
            sims = np.array([R[at[r["ref"]]] @ qv for r, _ in found])
            ref = f"list:{q['id']}"
            pool[ref] = L.passage(found, keys[q["id"]], np.argsort(-sims) if len(found) else None)
            extra.append({**b, "cond": "rrf+list", "top": [ref] + shown[q["id"]], "list": {"keys": keys[q["id"]], "rows": len(found)}})
    return qs, pool, base, extra


async def answer_listset_empty(name: str = "note2") -> None:
    """The rrf+list answers whose list matched no row, answered again with today's empty-list note (same answerer and
    judge, temperature 0; references as corrected in reference_fixes.jsonl). Written to t0_listset_<name>.jsonl and
    laid over the stored answers by `listsetsummary <batch> <name>`."""
    qs, pool, base, extra = await listset_build()
    rows = [b for b in extra if b["list"]["rows"] == 0]
    fx = fixes()
    by_id = {}
    for q in qs:
        f = fx.get(q["id"])
        by_id[q["id"]] = {**q, "answer": f["answer"], "evidence": f.get("evidence") or q["evidence"]} if f else q
    print(f"{len(rows)} rrf+list answers had an empty list: {', '.join(b['qid'] for b in rows)}")
    for b in rows:
        print(f"  {b['qid']}: {pool[b['top'][0]]}")
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(one(client, sem, by_id[b["qid"]], b, pool, temperature=0) for b in rows))
    before = {(r["qid"], r["cond"]): r["verdict"] for r in map(json.loads, (OUT / "t0_listset.jsonl").open())}
    out = [{**r, "verdict_before": before.get((r["qid"], r["cond"])), "note": name} for r in out]
    (OUT / f"t0_listset_{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    for r in out:
        print(f"{r['qid']:24} {r['cond']:9} {r['verdict_before']:>8} -> {r['verdict']} | {(r['answer'] or '')[:200]!r}")


async def answer_own(name: str = "own", base: str | None = None, old_style: str = "named") -> None:
    """The carrier's own printed level (owner, 2026-12-22). New keys (prompt with own_levels) against the keys before
    (runs_<tag>/question_keys*.before_<name>.jsonl), both turned into list passages by today's code. base: the run
    whose answers stand before this one (None = the list run, t0_DYN-list.jsonl and the list set as stored; "own" =
    t0_DYN-own.jsonl and t0_listset_own.jsonl laid over). old_style: the list line style the base run's passages had
    ("path" for runs before the named style; the new passages are always today's default). A question whose
    passage is the same keeps its stored answer; one whose passage changed is answered again with the new list and the
    same merged-search passages (same answerer and judge, temperature 0), or, when it now gets no list, takes its
    merged-search answer. Writes t0_DYN-<name>.jsonl (all 261; `searchsummary <name>`) and t0_listset_<name>.jsonl
    (changed list-set rows only; `listsetsummary list-10 note2 [<base>] <name>`)."""
    import dyn_list as L
    from paths import RUNS
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    keys_of = lambda f: {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / f).open())}

    def build(k: dict, qv, style: str = "named") -> str | None:
        found = L.filtered(rows, k)
        if found is None:
            return None
        sims = np.array([R[at[r["ref"]]] @ qv for r, _ in found])
        return L.passage(found, k, np.argsort(-sims) if len(found) else None, style)

    jobs, out261, out_ls = [], [], []
    # the 261 questions
    qs = all_questions()
    Q = await vectors("questions", [q["question"] for q in qs])
    old_k, new_k = keys_of(f"question_keys.before_{name}.jsonl"), keys_of("question_keys.jsonl")
    cur = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{base or 'list'}.jsonl").open())}
    rrf = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN-rrf.jsonl").open())}
    for q, qv in zip(qs, Q):
        o, n = build(old_k[q["id"]], qv, old_style), build(new_k[q["id"]], qv)
        if o == n:  # kept as it stands; a "changed" mark from the base run is not this run's
            out261.append({**{k: v for k, v in cur[q["id"]].items() if k != "changed"}, "cond": f"DYN-{name}"})
        elif n is None:
            out261.append({**rrf[q["id"]], "cond": f"DYN-{name}", "list": None, "changed": "no list now"})
        else:
            ref = f"list:{q['id']}"
            pool[ref] = n
            jobs.append(("261", q, {**{k: rrf[q["id"]][k] for k in ("qid", "set", "guide", "topic")}, "cond": f"DYN-{name}",
                                    "temperature": 0, "top": [ref] + rrf[q["id"]]["top"], "changed": "list",
                                    "list": {"keys": new_k[q["id"]], "rows": n.count("\n- ")}}))
    # the list set (references as corrected)
    fx = fixes()
    lq = []
    for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open()):
        f = fx.get(q["id"])
        lq.append({**q, "answer": f["answer"], "evidence": f.get("evidence") or q["evidence"]} if f else q)
    LQ = await vectors("list_questions", [q["question"] for q in lq])
    old_k, new_k = keys_of(f"question_keys_listset.before_{name}.jsonl"), keys_of("question_keys_listset.jsonl")
    shown = {r["qid"]: r["top"] for r in map(json.loads, (OUT / "search_rrf_listset.jsonl").open())}
    ls_rrf = {r["qid"]: r for r in map(json.loads, (OUT / "t0_listset.jsonl").open()) if r["cond"] == "rrf"}
    ls_cur = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / "t0_listset.jsonl").open()) if r["cond"] == "rrf+list"}
    for f in ("t0_listset_rejudged_list-10.jsonl", "t0_listset_note2.jsonl") + ((f"t0_listset_{base}.jsonl",) if base else ()):
        for r in map(json.loads, (OUT / f).open()):
            if r["cond"] == "rrf":
                ls_rrf[r["qid"]] = r
            else:
                ls_cur[r["qid"]] = r["verdict"]
    for q, qv in zip(lq, LQ):
        o, n = build(old_k[q["id"]], qv, old_style), build(new_k[q["id"]], qv)
        if o == n:
            continue
        if n is None:
            out_ls.append({**ls_rrf[q["id"]], "cond": "rrf+list", "list": None, "changed": "no list now"})
            continue
        ref = f"list:{q['id']}"
        pool[ref] = n
        jobs.append(("ls", q, {"qid": q["id"], "set": "list", "guide": q["guide"], "topic": "list", "temperature": 0,
                               "filter": q["filter"], "cond": "rrf+list", "top": [ref] + shown[q["id"]], "changed": "list",
                               "list": {"keys": new_k[q["id"]]}}))
    print(f"answered again: {sum(j[0] == '261' for j in jobs)} of the 261, {sum(j[0] == 'ls' for j in jobs)} of the list set; "
          f"no list now: {sum(r.get('changed') == 'no list now' for r in out261)} + {len(out_ls)}")
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pool, temperature=0) for _, q, b in jobs))
    for (where, _, _), r in zip(jobs, res):
        (out261 if where == "261" else out_ls).append(r)
    (OUT / f"t0_DYN-{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out261))
    (OUT / f"t0_listset_{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out_ls))
    (OUT / f"{name}_passages.jsonl").write_text("".join(json.dumps({"qid": b["qid"], "text": pool[b["top"][0]]}, ensure_ascii=False) + "\n"
                                                        for _, _, b in jobs))
    for r in sorted([x for x in out261 if x.get("changed")] + out_ls, key=lambda x: x["qid"]):
        before = cur[r["qid"]]["verdict"] if r["qid"] in cur else ls_cur[r["qid"]]
        print(f"  {r['qid']:34} {r.get('changed'):12} {before:>12} -> {r['verdict']}")
    search_summary(name)
    listset_summary("list-10", "note2", *([base] if base else []), name)


async def answer_reread(name: str = "v11", old: str = "v10", base: str = "sep", dry: bool = False) -> None:
    """v11 (DYNAMIC_RULES.md, version 11): the guides read again. Each question's shown context (its list passage, if
    any, and the merged search's 10 passages, as text) is built from <old>'s outputs and from this run's (same keys
    and query vectors); only questions whose context differs are answered again, same answerer and judge at
    temperature 0, references as corrected. The others keep <base>'s answer. Writes t0_DYN-<name>.jsonl (all 261),
    t0_listset_<name>.jsonl and t0_listset_<base>full.jsonl (rrf+list, all of the list set, now and before), and
    <name>_passages.jsonl. dry: count only, no call."""
    import dyn_list as L
    from paths import RUNS
    OO, OR = HERE / f"out_{old}", HERE / f"runs_{old}"

    async def vecs(out, vname: str, texts: list[str]) -> np.ndarray:
        f = out / f"{vname}.vec.npy"
        if f.exists() and np.load(f).shape[0] == len(texts):
            v = np.load(f)
        elif out == OUT:
            v = await embed(texts)
            np.save(f, v)
        else:
            raise SystemExit(f"{f} missing or of another size")
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    async def state(out, runs) -> dict:
        d = {g: json.loads((out / f"{g}.json").read_text()) for g in PILOT}
        rows = L.grid_rows(d)
        keys = lambda f: {r["qid"]: r["keys"] for r in map(json.loads, (runs / f).open())}
        shown = lambda f: {r["qid"]: r["top"] for r in map(json.loads, (out / f).open())}
        return {"pool": {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}, "rows": rows,
                "R": await vecs(out, "grid_rows", [r["text"] for r in rows]), "at": {r["ref"]: i for i, r in enumerate(rows)},
                "own": L.own_levels(rows), "k261": keys("question_keys.jsonl"), "kls": keys("question_keys_listset.jsonl"),
                "s261": shown("search_rrf.jsonl"), "sls": shown("search_rrf_listset.jsonl")}

    def ctx(st: dict, k: dict, top10: list[str], qv) -> tuple:
        found = L.filtered(st["rows"], k)
        lst = None
        if found is not None:
            sims = np.array([st["R"][st["at"][r["ref"]]] @ qv for r, _ in found])
            lst = L.passage(found, k, np.argsort(-sims) if len(found) else None)
        return lst, [st["pool"][r] for r in top10]

    o, n = await state(OO, OR), await state(OUT, RUNS)
    if o["own"] != n["own"]:
        for c in sorted(set(o["own"]) | set(n["own"])):
            if o["own"].get(c) != n["own"].get(c):
                print(f"  own levels {c}: {o['own'].get(c)} -> {n['own'].get(c)}")
        raise SystemExit("a carrier's own levels changed: the keys must be asked again first")
    pool, jobs, mism = dict(n["pool"]), [], []
    # the 261 questions
    qs = all_questions()
    Q = await vecs(OUT, "questions", [q["question"] for q in qs])
    was = {r["qid"]: r for r in map(json.loads, (OO / f"t0_DYN-{base}.jsonl").open())}
    was_text = {r["qid"]: r["text"] for r in map(json.loads, (OO / f"{base}_passages.jsonl").open())}
    out261 = []
    for q, qv in zip(qs, Q):
        i = q["id"]
        ol, otop = ctx(o, o["k261"][i], o["s261"][i], qv)
        nl, ntop = ctx(n, n["k261"][i], n["s261"][i], qv)
        if was[i]["top"] != ([f"list:{i}"] if ol is not None else []) + o["s261"][i] or (i in was_text and was_text[i] != ol):
            mism.append(i)  # the base answer was not given on the context rebuilt here
        if (ol, otop) == (nl, ntop):
            out261.append({**{k: v for k, v in was[i].items() if k != "changed"}, "cond": f"DYN-{name}"})
            continue
        top = n["s261"][i]
        if nl is not None:
            pool[f"list:{i}"] = nl
            top = [f"list:{i}"] + top
        why = "+".join(x for x, a, b in (("list", ol, nl), ("search", otop, ntop)) if a != b)
        jobs.append(("261", q, {**{k: was[i][k] for k in ("qid", "set", "guide", "topic")}, "cond": f"DYN-{name}", "temperature": 0,
                                "top": top, "changed": why, "list": {"keys": n["k261"][i]} if nl is not None else None}))
    # the list set (references as corrected)
    fx = fixes()
    lq = []
    for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open()):
        f = fx.get(q["id"])
        lq.append({**q, "answer": f["answer"], "evidence": f.get("evidence") or q["evidence"]} if f else q)
    LQ = await vecs(OUT, "list_questions", [q["question"] for q in lq])
    rrf = {r["qid"]: r for r in map(json.loads, (OO / "t0_listset.jsonl").open()) if r["cond"] == "rrf"}
    for r in map(json.loads, (OO / "t0_listset_rejudged_list-10.jsonl").open()):
        if r["cond"] == "rrf":
            rrf[r["qid"]] = r
    was_ls = {}  # rrf+list as it stands at <base>: each later answer file holds only the questions it answered again
    for fn in ("t0_listset.jsonl", "t0_listset_rejudged_list-10.jsonl", "t0_listset_note2.jsonl", "t0_listset_own.jsonl",
               "t0_listset_own2.jsonl", f"t0_listset_{base}.jsonl"):
        for r in map(json.loads, (OO / fn).open()):
            if r["cond"] == "rrf+list":
                was_ls[r["qid"]] = r
    before_ls, out_ls = [], []
    for q, qv in zip(lq, LQ):
        i = q["id"]
        ol, otop = ctx(o, o["kls"][i], o["sls"][i], qv)
        nl, ntop = ctx(n, n["kls"][i], n["sls"][i], qv)
        b = {**rrf[i], "cond": "rrf+list", "list": None} if ol is None else was_ls.get(i)
        if b is None or b["top"] != ([f"list:{i}"] if ol is not None else []) + o["sls"][i] or (i in was_text and was_text[i] != ol):
            mism.append(i)
        before_ls.append(b)
        if (ol, otop) == (nl, ntop):
            out_ls.append(b)
            continue
        top = n["sls"][i]
        if nl is not None:
            pool[f"list:{i}"] = nl
            top = [f"list:{i}"] + top
        why = "+".join(x for x, a, c in (("list", ol, nl), ("search", otop, ntop)) if a != c)
        jobs.append(("ls", q, {"qid": i, "set": "list", "guide": q["guide"], "topic": "list", "temperature": 0, "filter": q["filter"],
                               "cond": "rrf+list", "top": top, "changed": why, "list": {"keys": n["kls"][i]} if nl is not None else None}))
    print(f"base contexts not rebuilt exactly: {len(mism)} {mism[:10]}")
    print(f"to answer again: {sum(j[0] == '261' for j in jobs)} of the 261, {sum(j[0] == 'ls' for j in jobs)} of the list set; "
          f"why: {dict(Counter(j[2]['changed'] for j in jobs))}")
    if dry or mism:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pool, temperature=0) for _, q, b in jobs))
    new_ls = {}
    for (where, _, _), r in zip(jobs, res):
        if where == "261":
            out261.append(r)
        else:
            new_ls[r["qid"]] = r
    out_ls = [new_ls.get(b["qid"], b) for b in out_ls] + [r for q, r in new_ls.items() if q not in {b["qid"] for b in out_ls}]
    w = lambda f, rows: (OUT / f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    w(f"t0_DYN-{name}.jsonl", out261)
    w(f"t0_listset_{name}.jsonl", out_ls)
    w(f"t0_listset_{base}full.jsonl", before_ls)
    w(f"{name}_passages.jsonl", [{"qid": b["qid"], "text": pool[b["top"][0]]} for _, _, b in jobs if b["list"] is not None])
    vb = {**{i: r["verdict"] for i, r in was.items()}, **{b["qid"]: b["verdict"] for b in before_ls}}
    for r in sorted(res, key=lambda x: x["qid"]):
        print(f"  {r['qid']:34} {r['changed']:12} {vb[r['qid']]:>12} -> {r['verdict']}")
    search_summary(name)
    V = {r["qid"]: r["verdict"] for r in out261}
    g = sum(V[i] == "correct" and was[i]["verdict"] != "correct" for i in V)
    l = sum(V[i] != "correct" and was[i]["verdict"] == "correct" for i in V)
    print(f"  DYN-{name} vs DYN-{base}: +{g} -{l}  p={sign(g, l):.3f}")
    print(f"list set before ({base}, all rrf+list as they stood):")
    listset_summary("list-10", f"{base}full")
    print(f"list set now ({name}):")
    listset_summary("list-10", name)


SEG_LAYERS = ("t0_listset.jsonl", "t0_listset_rejudged_list-10.jsonl", "t0_listset_v11.jsonl", "t0_listset_ns.jsonl",
              "t0_listset_cut-1.jsonl")  # the list set's answers as they stand before the segment key, laid over in order


async def answer_seg(name: str = "seg", dry: bool = False) -> None:
    """Segment key (DYNAMIC_RULES.md, "Segment key"). Keys before (runs_<tag>/question_keys*.before_seg.jsonl, today's
    prompt) and now (the prompt with the sections slot), both turned into list passages by today's code.
    Segment set (questions/segment_questions.jsonl, test-only): every question answered on rrf (the merged search's
    10), rrf+list (the list from the keys before, then the 10) and rrf+seg (the list from the new keys, then the 10);
    a condition whose context is the same text as another's takes that answer (no call). 261 and list set: a question
    whose list passage changed is answered again, the rest keep their answer as it stands (261: t0_DYN-v11 with batch
    ns; list set: SEG_LAYERS). Same answerer and judge (prompts/judge.txt), temperature 0, references as corrected.
    Writes t0_segset_<name>.jsonl, t0_DYN-<name>.jsonl (all 261), t0_listset_<name>.jsonl (changed rrf+list rows),
    <name>_passages.jsonl. dry: count only, no call."""
    import dyn_list as L
    from paths import RUNS
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    keys_of = lambda f: {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / f).open())}
    shown_of = lambda f: {r["qid"]: r["top"] for r in map(json.loads, (OUT / f).open())}
    fx = fixes()
    fixed = lambda q: {**q, "answer": fx[q["id"]]["answer"], "evidence": fx[q["id"]].get("evidence") or q["evidence"]} if q["id"] in fx else q

    def build(k: dict, qv) -> str | None:
        found = L.filtered(rows, k)
        if found is None:
            return None
        sims = np.array([R[at[r["ref"]]] @ qv for r, _ in found])
        return L.passage(found, k, np.argsort(-sims) if len(found) else None)

    pool10 = {x["ref"]: x["text"] for g in PILOT for x in (lambda j: j["chunks"] + j["params"])(json.loads((HERE / "out_v10" / f"{g}.json").read_text()))}

    def same_ctx(stored: list[str], want: list[str]) -> bool:
        """The standing answer's passages are the wanted ones: same refs, or (an answer v11 kept from v10 because its
        text was the same) v10's text at the stored refs equals today's text at the wanted refs."""
        if stored == want:
            return True
        cut = lambda t: [r for r in t if not r.startswith("list:")]
        return [r for r in stored if r.startswith("list:")] == [r for r in want if r.startswith("list:")] and \
            [pool10.get(r) for r in cut(stored)] == [pool[r] for r in cut(want)]

    def why(o: dict, n: dict) -> str:
        """What moved between the keys: a section key given now, and/or the other keys (asked again, not at temperature 0)."""
        other = [k for k in ("list", "carriers", "lines", "levels", "own_levels") if o.get(k) != n.get(k)]
        return "+".join((["section"] if n.get("sections") else []) + (["other keys: " + ",".join(other)] if other else [])) or "same keys"

    jobs, mism, same = [], [], []
    # the segment set: three conditions
    sq = [fixed(json.loads(l)) for l in (HERE.parent / "questions/segment_questions.jsonl").open()]
    SQ = await vectors("segment_questions", [q["question"] for q in sq])
    s_seg = shown_of("search_rrf_segset.jsonl")
    ko, kn = keys_of("question_keys_segset.before_seg.jsonl"), keys_of("question_keys_segset.jsonl")
    for q, qv in zip(sq, SQ):
        i = q["id"]
        b = {"qid": i, "set": "segment", "guide": q["guide"], "topic": "segment", "temperature": 0, "filter": q["filter"]}
        jobs.append(("seg", q, {**b, "cond": "rrf", "top": s_seg[i], "list": None}))
        lo, ln = build(ko[i], qv), build(kn[i], qv)
        if lo is not None:
            pool[f"list:{i}"] = lo
            jobs.append(("seg", q, {**b, "cond": "rrf+list", "top": [f"list:{i}"] + s_seg[i], "list": {"keys": ko[i]}}))
        else:
            same.append((i, "rrf+list", "rrf"))
        if ln is None:
            same.append((i, "rrf+seg", "rrf"))
        elif ln == lo:
            same.append((i, "rrf+seg", "rrf+list"))
        else:
            pool[f"seglist:{i}"] = ln
            jobs.append(("seg", q, {**b, "cond": "rrf+seg", "top": [f"seglist:{i}"] + s_seg[i], "list": {"keys": kn[i]},
                                    "changed": why(ko[i], kn[i])}))
    # the 261 questions
    qs = all_questions()
    Q = await vectors("questions", [q["question"] for q in qs])
    s261 = shown_of("search_rrf.jsonl")
    stand = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN-v11.jsonl").open())}
    for r in map(json.loads, (OUT / "t0_rejudged_ns.jsonl").open()):
        if r["cond"] == "DYN-v11":
            stand[r["qid"]] = r
    was_text = {r["qid"]: r["text"] for r in map(json.loads, (OUT / "v11_passages.jsonl").open())}
    ko, kn = keys_of("question_keys.before_seg.jsonl"), keys_of("question_keys.jsonl")
    out261 = []
    for q, qv in zip(qs, Q):
        i = q["id"]
        lo, ln = build(ko[i], qv), build(kn[i], qv)
        if not same_ctx(stand[i]["top"], ([f"list:{i}"] if lo is not None else []) + s261[i]) or (i in was_text and was_text[i] != lo):
            mism.append(i)  # the standing answer was not given on the context rebuilt here
        if lo == ln:
            out261.append({**{k: v for k, v in stand[i].items() if k != "changed"}, "cond": f"DYN-{name}"})
            continue
        top = s261[i]
        if ln is not None:
            pool[f"list:{i}"] = ln
            top = [f"list:{i}"] + top
        jobs.append(("261", q, {**{k: stand[i][k] for k in ("qid", "set", "guide", "topic")}, "cond": f"DYN-{name}", "temperature": 0,
                                "top": top, "changed": why(ko[i], kn[i]), "list": {"keys": kn[i]} if ln is not None else None}))
    # the list set (rrf+list only; rrf is unchanged)
    lq = [fixed(json.loads(l)) for l in (HERE.parent / "questions/list_questions.jsonl").open()]
    LQ = await vectors("list_questions", [q["question"] for q in lq])
    s_ls = shown_of("search_rrf_listset.jsonl")
    st_ls = {}
    for fn in SEG_LAYERS:
        for r in map(json.loads, (OUT / fn).open()):
            if r["cond"] == "rrf+list":
                st_ls[r["qid"]] = r
    ko, kn = keys_of("question_keys_listset.before_seg.jsonl"), keys_of("question_keys_listset.jsonl")
    for q, qv in zip(lq, LQ):
        i = q["id"]
        lo, ln = build(ko[i], qv), build(kn[i], qv)
        if not same_ctx(st_ls[i]["top"], ([f"list:{i}"] if lo is not None else []) + s_ls[i]):
            mism.append(i)
        if lo == ln:
            continue
        top = s_ls[i]
        if ln is not None:
            pool[f"list:{i}"] = ln
            top = [f"list:{i}"] + top
        jobs.append(("ls", q, {"qid": i, "set": "list", "guide": q["guide"], "topic": "list", "temperature": 0, "filter": q["filter"],
                               "cond": "rrf+list", "top": top, "changed": why(ko[i], kn[i]),
                               "list": {"keys": kn[i]} if ln is not None else None}))
    print(f"standing contexts not rebuilt exactly: {len(mism)} {mism[:10]}")
    print(f"segment set: {sum(j[0] == 'seg' for j in jobs)} answers to give, {len(same)} taken from a condition with the same text: "
          + ", ".join(f"{i[-2:]} {c}={s}" for i, c, s in same))
    for w in ("261", "ls"):
        print(f"{w}: to answer again {sum(j[0] == w for j in jobs)}; why: {dict(Counter(j[2]['changed'] for j in jobs if j[0] == w))}")
    for where, q, b in jobs:
        if where != "seg" or b["cond"] == "rrf+seg":
            print(f"  {where:3} {q['id']:34} {b['changed']:28} {json.dumps((b['list'] or {}).get('keys', {}).get('sections'))}")
    if dry or mism:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pool, temperature=0) for _, q, b in jobs))
    seg = {(r["qid"], r["cond"]): r for (w, _, _), r in zip(jobs, res) if w == "seg"}
    for i, c, s in same:
        seg[(i, c)] = {**seg[(i, s)], "cond": c, "same_as": s}
    out261 += [r for (w, _, _), r in zip(jobs, res) if w == "261"]
    out_ls = [r for (w, _, _), r in zip(jobs, res) if w == "ls"]
    wr = lambda f, rs: (OUT / f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    wr(f"t0_segset_{name}.jsonl", sorted(seg.values(), key=lambda r: (r["qid"], r["cond"])))
    wr(f"t0_DYN-{name}.jsonl", out261)
    wr(f"t0_listset_{name}.jsonl", out_ls)
    wr(f"{name}_passages.jsonl", [{"qid": b["qid"], "cond": b["cond"], "text": pool[b["top"][0]]} for _, _, b in jobs
                                  if b["list"] is not None])
    for (w, q, b), r in zip(jobs, res):
        if w != "seg":
            before = stand[q["id"]]["verdict"] if w == "261" else st_ls[q["id"]]["verdict"]
            print(f"  {w:3} {q['id']:34} {b['changed']:28} {before:>12} -> {r['verdict']}")
    segset_summary(name)
    search_summary(name, ("v10-13", "tp-11", "ns"))
    V = {r["qid"]: r["verdict"] for r in out261}
    g = sum(V[i] == "correct" and stand[i]["verdict"] != "correct" for i in V)
    l = sum(V[i] != "correct" and stand[i]["verdict"] == "correct" for i in V)
    print(f"  DYN-{name} vs DYN-v11 as it stood (with ns): +{g} -{l}  p={sign(g, l):.3f}")
    print("list set before (v11, ns, cut-1):")
    listset_summary("list-10", "v11", "ns", "cut-1")
    print(f"list set now ({name}):")
    listset_summary("list-10", "v11", "ns", "cut-1", name)


def segset_summary(name: str = "seg") -> None:
    """The segment set by condition (rrf, rrf+list, rrf+seg), with the owner's standing scoring rule applied as on the
    list set (standing_rule; not for "none" questions); overrides are printed."""
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/segment_questions.jsonl").open())}
    fx = fixes()
    V = defaultdict(dict)
    for r in map(json.loads, (OUT / f"t0_segset_{name}.jsonl").open()):
        V[r["qid"]][r["cond"]] = r["verdict"]
        ref = (fx.get(r["qid"]) or qs[r["qid"]])["answer"]
        if r["verdict"] in ("partial", "wrong") and standing_rule(qs[r["qid"]], ref, r.get("answer") or ""):
            print(f"  standing rule: {r['qid']:22} {r['cond']:9} judge {r['verdict']:>7} -> correct")
            V[r["qid"]][r["cond"]] = "correct"
    conds = ("rrf", "rrf+list", "rrf+seg")
    groups = {"ALL": list(V), "answer none": [q for q in V if qs[q]["filter"]["n"] == 0],
              "1-3 classes": [q for q in V if 1 <= qs[q]["filter"]["n"] <= 3], "4-15 classes": [q for q in V if qs[q]["filter"]["n"] >= 4]}
    for gname, ids in groups.items():
        cells = []
        for c in conds:
            vs = [V[q].get(c) for q in ids]
            cells.append(f"{c} {vs.count('correct'):2}/{vs.count('partial'):2}/{vs.count('wrong'):2}/{vs.count('not_answered'):2}")
        print(f"{gname:12} n={len(ids):2}  right/partial/wrong/not_answered  " + " | ".join(cells))
    for a, b in (("rrf+seg", "rrf+list"), ("rrf+list", "rrf"), ("rrf+seg", "rrf")):
        g = sum(V[q][a] == "correct" and V[q][b] != "correct" for q in V)
        l = sum(V[q][a] != "correct" and V[q][b] == "correct" for q in V)
        print(f"  {a} vs {b}: right +{g} -{l}  p={sign(g, l):.3f}")
    for q in sorted(V):
        print(f"  {q:22} n={qs[q]['filter']['n']:2} {qs[q]['filter']['segment']:20} " + "  ".join(f"{c} {V[q][c]}" for c in conds))


LS_NOW = ("t0_listset.jsonl", "t0_listset_rejudged_list-10.jsonl", "t0_listset_v11.jsonl", "t0_listset_ns.jsonl",
          "t0_listset_cut-1.jsonl", "t0_listset_seg.jsonl", "t0_listset_cut-2.jsonl")  # the list set as it stands (2026-12-23)
PICK_CONDS = {"ls": ("rrf+list", "rrf+pick", "rrf+pickfirst"), "261": ("DYN-seg", "DYN-pick", "DYN-pickfirst"),
              "seg": ("rrf+seg", "rrf+seg+pick", "rrf+seg+pickfirst")}  # standing condition, then the two new ones


async def answer_pick(name: str = "pick", dry: bool = False) -> None:
    """Row pick (DYNAMIC_RULES.md, "Row pick"; run `dyn_list.py pick` first). For every question of the list set, the
    261 and the segment set whose list (today's keys) has rows, two passages from the cached picks: pick (only the rows
    judged to fit) and pickfirst (those first, then the other matched rows), each before the merged search's 10, in
    place of today's list passage; answered and judged at temperature 0 (same answerer, prompts/judge.txt, references
    as corrected). Every other question keeps its answer as it stands (list set LS_NOW; 261 t0_DYN-seg; segment set
    t0_segset_seg rrf+seg). Checks first that the standing answers' contexts are today's (search refs; list passage
    text where it was recorded) and that every pick is for today's list. Writes t0_listset_<name>.jsonl,
    t0_segset_<name>.jsonl, t0_DYN-<name>.jsonl and t0_DYN-<name>first.jsonl (all 261), <name>_passages.jsonl.
    dry: checks and counts only, no call."""
    import dyn_list as L
    from paths import RUNS
    d = docs(PILOT)
    pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    pool10 = {x["ref"]: x["text"] for g in PILOT for x in (lambda j: j["chunks"] + j["params"])(json.loads((HERE / "out_v10" / f"{g}.json").read_text()))}
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    keys_of = lambda f: {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / f).open())}
    shown_of = lambda f: {r["qid"]: r["top"] for r in map(json.loads, (OUT / f).open())}
    fx = fixes()
    fixed = lambda q: {**q, "answer": fx[q["id"]]["answer"], "evidence": fx[q["id"]].get("evidence") or q["evidence"]} if q["id"] in fx else q
    text_was = {r["qid"]: r["text"] for r in map(json.loads, (OUT / "v11_passages.jsonl").open())}
    for r in map(json.loads, (OUT / "seg_passages.jsonl").open()):
        if r["cond"] in ("DYN-seg", "rrf+seg"):
            text_was[r["qid"]] = r["text"]
    stand: dict[str, dict] = {"ls": {}, "261": {}, "seg": {}}
    for fn in LS_NOW:
        for r in map(json.loads, (OUT / fn).open()):
            if r["cond"] == "rrf+list":
                stand["ls"][r["qid"]] = r
    stand["261"] = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN-seg.jsonl").open())}
    stand["seg"] = {r["qid"]: r for r in map(json.loads, (OUT / "t0_segset_seg.jsonl").open()) if r["cond"] == "rrf+seg"}
    sets = {"ls": ([fixed(json.loads(l)) for l in (HERE.parent / "questions/list_questions.jsonl").open()], "list_questions",
                   "search_rrf_listset.jsonl", "question_keys_listset.jsonl", "row_pick_listset"),
            "261": (all_questions(), "questions", "search_rrf.jsonl", "question_keys.jsonl", "row_pick"),
            "seg": ([fixed(json.loads(l)) for l in (HERE.parent / "questions/segment_questions.jsonl").open()], "segment_questions",
                    "search_rrf_segset.jsonl", "question_keys_segset.jsonl", "row_pick_segset")}
    jobs, mism, checked = [], [], Counter()
    for w, (qs, vname, sname, kname, pname) in sets.items():
        Q = await vectors(vname, [q["question"] for q in qs])
        shown, keys, picks = shown_of(sname), keys_of(kname), L.picks_of(pname)
        for q, qv in zip(qs, Q):
            i, k = q["id"], keys[q["id"]]
            found = L.filtered(rows, k)
            if not found:
                continue  # no list, or an empty one: today's text stands
            rank = np.argsort(-np.array([R[at[r["ref"]]] @ qv for r, _ in found]))
            today = L.passage(found, k, rank)
            st = stand[w][i]
            cut = [r for r in st["top"] if ":" not in r or not r.split(":")[0].endswith("list")]
            if cut != shown[i] and [pool10.get(r) for r in cut] != [pool[r] for r in shown[i]]:
                mism.append((w, i, "search"))
            if i in text_was:
                checked[w] += 1
                if text_was[i] != today:
                    mism.append((w, i, "list text"))
            pk = picks.get(i)
            if pk is None or pk["refs"] != [r["ref"] for r, _ in found]:
                mism.append((w, i, "picks"))
                continue
            picked = set(pk["picked"])
            base = {k2: st[k2] for k2 in ("qid", "set", "guide", "topic") if k2 in st}
            if "filter" in q:
                base["filter"] = q["filter"]
            for c, first in zip(PICK_CONDS[w][1:], (False, True)):
                ref = f"{c.split('+')[-1].replace('DYN-', '')}:{i}"
                pool[ref] = L.pick_passage(found, k, rank, picked, first)
                jobs.append((w, q, {**base, "cond": c, "temperature": 0, "top": [ref] + shown[i],
                                    "list": {"keys": k, "rows": len(found), "picked": len(picked)}}))
    print(f"standing contexts checked by list text: {dict(checked)}; not today's or no picks: {len(mism)} {mism[:10]}")
    for w in sets:
        print(f"{w}: answers to give {sum(j[0] == w for j in jobs)}")
    est = sum(len(ANSWER_PROMPT.format(question=q["question"], passages="\n\n".join(pool[r] for r in b["top"]))) for _, q, b in jobs)
    print(f"answer prompts: {est} characters (~{est // 4} tokens)")
    if dry or mism:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pool, temperature=0) for _, q, b in jobs))
    wr = lambda f, rs: (OUT / f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    got = defaultdict(dict)
    for (w, _, b), r in zip(jobs, res):
        got[b["cond"]][b["qid"]] = r
    wr(f"t0_listset_{name}.jsonl", [r for (w, _, _), r in zip(jobs, res) if w == "ls"])
    wr(f"t0_segset_{name}.jsonl", [r for (w, _, _), r in zip(jobs, res) if w == "seg"])
    for c, f in (("DYN-pick", name), ("DYN-pickfirst", f"{name}first")):
        wr(f"t0_DYN-{f}.jsonl", [{**got[c][i], "cond": f"DYN-{f}"} if i in got[c] else
                                 {**{k2: v for k2, v in r.items() if k2 != "changed"}, "cond": f"DYN-{f}"}
                                 for i, r in stand["261"].items()])
    wr(f"{name}_passages.jsonl", [{"qid": b["qid"], "cond": b["cond"], "text": pool[b["top"][0]]} for _, _, b in jobs])
    print(f"errors: {sum(r['verdict'] == 'error' for r in res)}")
    pick_summary(name)


def pick_summary(name: str = "pick", *after: str) -> None:
    """Row pick: each set by condition against the answers as they stand, the owner's standing scoring rule applied
    (list and segment sets; not for "none" questions); a question with no new answer keeps its standing one. Then
    the 261 (searchsummary for both), and, scoring only, the picks against the list set's references by name. after:
    list-set answer files t0_listset_<x>.jsonl laid over last (e.g. a later reference batch). Since 2026-12-23 (owner,
    "continue") rrf+pickfirst is the list set's standing condition, rrf+seg+pickfirst the segment set's, and
    t0_DYN-pickfirst the 261's."""
    import dyn_list as L
    from paths import RUNS
    fx = fixes()
    for w, qfile, now, new in (("ls", "list_questions.jsonl", LS_NOW, (f"t0_listset_{name}.jsonl",) + tuple(f"t0_listset_{x}.jsonl" for x in after)),
                               ("seg", "segment_questions.jsonl", ("t0_segset_seg.jsonl",), (f"t0_segset_{name}.jsonl",))):
        qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions" / qfile).open())}
        V, A = defaultdict(dict), defaultdict(dict)
        for fn in now + new:
            for r in map(json.loads, (OUT / fn).open()):
                V[r["qid"]][r["cond"]], A[r["qid"]][r["cond"]] = r["verdict"], r.get("answer")
        conds = PICK_CONDS[w]
        for i in V:
            for c in conds[1:]:
                if c not in V[i]:
                    V[i][c], A[i][c] = V[i][conds[0]], A[i][conds[0]]
            ref = (fx.get(i) or qs[i])["answer"]
            for c in conds:
                if V[i][c] in ("partial", "wrong") and standing_rule(qs[i], ref, A[i][c] or ""):
                    print(f"  standing rule: {i:24} {c:18} judge {V[i][c]:>7} -> correct")
                    V[i][c] = "correct"
        print(f"{'list set' if w == 'ls' else 'segment set'} ({len(V)}), right / partial / wrong / not answered:")
        groups = {"ALL": list(V), "Penn": [q for q in V if "penn" in q], "AmTrust": [q for q in V if "amtrust" in q],
                  "answer none": [q for q in V if qs[q]["filter"]["n"] == 0],
                  "1-3 classes": [q for q in V if 1 <= qs[q]["filter"]["n"] <= 3],
                  "4+ classes": [q for q in V if qs[q]["filter"]["n"] >= 4]}
        for g, ids in groups.items():
            if ids:
                print(f"  {g:12} n={len(ids):2}  " + " | ".join(
                    f"{c} {[V[q][c] for q in ids].count('correct'):2}/{[V[q][c] for q in ids].count('partial'):2}/"
                    f"{[V[q][c] for q in ids].count('wrong'):2}/{[V[q][c] for q in ids].count('not_answered'):2}" for c in conds))
        for a, b in ((conds[1], conds[0]), (conds[2], conds[0]), (conds[2], conds[1])):
            g = sum(V[q][a] == "correct" and V[q][b] != "correct" for q in V)
            l = sum(V[q][a] != "correct" and V[q][b] == "correct" for q in V)
            print(f"  {a} vs {b}: right +{g} -{l}  p={sign(g, l):.3f}")
        for q in sorted(V):
            if len({V[q][c] for c in conds}) > 1:
                print(f"    {q:24} n={qs[q]['filter']['n']:2}  " + "  ".join(f"{c} {V[q][c]}" for c in conds))
    for f in (name, f"{name}first"):
        print(f"261, DYN-{f}:")
        search_summary(f, ("v10-13", "tp-11", "ns"))
        S = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / "t0_DYN-seg.jsonl").open())}
        N = {r["qid"]: r["verdict"] for r in map(json.loads, (OUT / f"t0_DYN-{f}.jsonl").open())}
        g = sum(N[i] == "correct" and S[i] != "correct" for i in N)
        l = sum(N[i] != "correct" and S[i] == "correct" for i in N)
        print(f"  DYN-{f} vs DYN-seg: +{g} -{l}  p={sign(g, l):.3f}; moved: "
              + ", ".join(f"{i} {S[i]}->{N[i]}" for i in sorted(N) if N[i] != S[i]))
    # scoring only: the picks against the list set's references, by name (approximate: truth names are cut ~85 chars)
    picks = L.picks_of("row_pick_listset")
    d = docs(PILOT)
    label = {r["ref"]: r["label"].split(" | ")[0] for r in L.grid_rows(d)}  # Penn's row names carry " | <class code>"
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open())}
    same = lambda a, b: _flat(a) == _flat(b) or (len(_flat(b)) >= 40 and _flat(a).startswith(_flat(b)))  # a truth name cut short
    tot = Counter()
    for i, pk in sorted(picks.items()):
        lists = ref_lists((fx.get(i) or qs[i])["answer"])
        if not lists:
            continue
        req, acc = lists
        listed = [label[r] for r in pk["refs"]]
        got = [label[r] for r in pk["picked"]]
        in_list = [x for x in req if any(same(l, x) for l in listed)]
        hit = [x for x in in_list if any(same(l, x) for l in got)]
        extra = [l for l in got if not any(same(l, x) for x in req + acc)]
        tot.update(req=len(req), in_list=len(in_list), picked=len(hit), extra=len(extra))
        if len(hit) < len(in_list) or extra:
            print(f"    {i:24} required {len(req):2} in list {len(in_list):2} picked {len(hit):2} extra {len(extra):2}  "
                  f"missed {[x[:50] for x in in_list if x not in hit][:3]} extra {[x[:50] for x in extra][:3]}")
    print(f"picks vs list-set references (by name, approximate): required {tot['req']}, in the list {tot['in_list']}, "
          f"picked {tot['picked']}; picked rows neither required nor acceptable {tot['extra']}")

FILL_BATCHES = ("v10-13", "tp-11", "ns", "sort-10")  # the 261's re-judged batches laid over DYN-pickfirst as it stands
FILL_SHAPED = ("facts-amtrust_bop-p4-q1", "facts-amtrust_bop-p5-q1", "facts-amtrust_bop-p17-q1", "amtrust_bop-p17-q2",
               "old-925c29a57847", "old-47b7c0aa7435")  # the six the rule was shaped on (DYNAMIC_RULES.md, "Section fill")


def pickfirst_now() -> dict[str, dict]:
    """The 261's answers as they stand (t0_DYN-pickfirst, FILL_BATCHES laid over for that condition)."""
    st = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN-pickfirst.jsonl").open())}
    for b in FILL_BATCHES:
        for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
            if r["cond"] == "DYN-pickfirst":
                st[r["qid"]] = {**st[r["qid"]], "verdict": r["verdict"], "reason": r.get("reason"), "rejudged": b}
    return st


async def answer_fill(name: str = "fill", dry: bool = False) -> None:
    """Section fill (DYNAMIC_RULES.md, "Section fill"; run `dyn_search.py fill` first). Each of the 261 whose 10 passages
    change (search_rrf_fill.jsonl vs search_rrf.jsonl) answered again and judged at temperature 0, the pickfirst list
    passage (pick_passages.jsonl, as it stands) kept before the 10; every other question keeps its answer and verdict as
    they stand (pickfirst_now). The list set and segment set must have no change, or nothing is called. Writes
    t0_DYN-<name>.jsonl (all 261) and <name>_passages.jsonl. dry: checks and counts only."""
    import dyn_search as S
    d = docs(PILOT)
    item = {x["ref"]: x for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    pool = {r: x["text"] for r, x in item.items()}
    sections = S.list_sections([c for g in PILOT for c in d[g]["chunks"]])
    for qset in ("listset", "segset"):  # the sets of 2026-12-28
        a = {r["qid"]: r["top"] for r in map(json.loads, (OUT / f"search_rrf_{qset}.jsonl").open())}
        b = {r["qid"]: r["top"] for r in map(json.loads, (OUT / f"search_rrf_fill_{qset}.jsonl").open())}
        if a != b:
            print(f"{qset}: {sum(a[i] != b[i] for i in a)} questions change; the rules say none: nothing called")
            return
    lp = {r["qid"]: r["text"] for r in map(json.loads, (OUT / "pick_passages.jsonl").open()) if r["cond"] == "DYN-pickfirst"}
    base = {r["qid"]: r["top"] for r in map(json.loads, (OUT / "search_rrf.jsonl").open())}
    fill = {r["qid"]: r for r in map(json.loads, (OUT / f"search_rrf_{name}.jsonl").open())}
    st = pickfirst_now()
    qs = {q["id"]: q for q in all_questions()}
    jobs, keep, bad = [], [], []
    for i, r in st.items():
        f = fill[i]
        if f["top"] == base[i]:
            keep.append({**r, "cond": f"DYN-{name}", "section": None})
            continue
        lists = [x for x in r["top"] if x.split(":")[0] not in PILOT]
        if any(not x.startswith("pickfirst:") or i not in lp for x in lists):
            bad.append((i, lists))
            continue
        for x in lists:
            pool[x] = lp[i]
        sref = f["top"][0]
        k = (f["section"][0], f["section"][1], tuple(f["section"][2]))
        pool[sref] = S.section_text(k, sections, item)
        jobs.append({**{k2: r[k2] for k2 in ("qid", "set", "guide", "topic") if k2 in r}, "cond": f"DYN-{name}",
                     "temperature": 0, "top": lists + f["top"], "list": r.get("list"), "section": f["section"]})
    est = sum(len(ANSWER_PROMPT.format(question=qs[b["qid"]]["question"], passages="\n\n".join(pool[x] for x in b["top"]))) for b in jobs)
    print(f"261: answer again {len(jobs)} (with a pickfirst list {sum(len(b['top']) > 10 for b in jobs)}), keep {len(keep)}, "
          f"unknown list passage {len(bad)} {bad[:3]}; answer prompts {est} characters (~{est // 4} tokens)")
    if dry or bad:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, qs[b["qid"]], b, pool, temperature=0) for b in jobs))
    by = {r["qid"]: r for r in keep + res}
    (OUT / f"t0_DYN-{name}.jsonl").write_text("".join(json.dumps(by[i], ensure_ascii=False) + "\n" for i in st))
    (OUT / f"{name}_passages.jsonl").write_text("".join(json.dumps({"qid": b["qid"], "section": b["section"], "text": pool[b["top"][-10]]},
                                                                   ensure_ascii=False) + "\n" for b in jobs))
    print(f"errors: {sum(r['verdict'] == 'error' for r in res)}")
    fill_summary(name)


def fill_summary(name: str = "fill") -> None:
    """Section fill against DYN-pickfirst as it stands: the 261, the changed questions (the six the rule was shaped on
    apart from the others), and searchsummary's comparison with T, PFh and v10."""
    st = {i: r["verdict"] for i, r in pickfirst_now().items()}
    new = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{name}.jsonl").open())}
    nv = {i: r["verdict"] for i, r in new.items()}
    changed = [i for i, r in new.items() if r.get("section")]
    cnt = lambda V, ids: "/".join(str([V[i] for i in ids].count(x)) for x in ("correct", "partial", "wrong"))
    print(f"261 right/partial/wrong: pickfirst {cnt(st, list(st))}  {name} {cnt(nv, list(st))}; errors {list(nv.values()).count('error')}")
    for label, ids in (("changed", changed), ("the six", [i for i in changed if i in FILL_SHAPED]),
                       ("other", [i for i in changed if i not in FILL_SHAPED])):
        g = sum(nv[i] == "correct" and st[i] != "correct" for i in ids)
        l = sum(nv[i] != "correct" and st[i] == "correct" for i in ids)
        w = sum(nv[i] == "wrong" for i in ids) - sum(st[i] == "wrong" for i in ids)
        print(f"  {label:8} n={len(ids):2}  pickfirst {cnt(st, ids)}  {name} {cnt(nv, ids)}  right +{g} -{l} p={sign(g, l):.3f}  wrong {w:+d}")
    for i in sorted(changed, key=lambda i: (i not in FILL_SHAPED, i)):
        if nv[i] != st[i]:
            print(f"    {i:36} {'six ' if i in FILL_SHAPED else ''}{st[i]:>8} -> {nv[i]:8} {(new[i].get('reason') or '')[:150]}")
    search_summary(name, FILL_BATCHES)


UNSEEN_CONDS = ("fill", "fill+pickfirst")  # the default 10; today's list path (pickfirst list passage) before them


async def answer_unseen(name: str = "unseen", dry: bool = False) -> None:
    """List questions on unseen grids (DYNAMIC_RULES.md, "List questions on unseen grids"; run `dyn_search.py
    unseenset`, `dyn_search.py fill`, `dyn_list.py keys unseenset` and `dyn_list.py pick unseenset` first). Each of
    questions/list_unseen.jsonl (EMC, Chubb) answered and judged at temperature 0 (same answerer, prompts/judge.txt) in
    two conditions: fill (the default 10: rrf with the section fill) and fill+pickfirst (today's list passage before
    those 10: the pickfirst passage when the list has rows, the empty-list note when it has none). A question with no
    list keeps its fill answer for both. Writes t0_unseen_<name>.jsonl and <name>_passages.jsonl. dry: counts only."""
    import dyn_list as L
    import dyn_search as S
    from paths import RUNS
    d = docs(PILOT)
    item = {x["ref"]: x for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    pool = {r: x["text"] for r, x in item.items()}
    sections = S.list_sections([c for g in PILOT for c in d[g]["chunks"]])
    rows = L.grid_rows(d)
    R = await vectors("grid_rows", [r["text"] for r in rows])
    at = {r["ref"]: i for i, r in enumerate(rows)}
    qs = [json.loads(l) for l in (HERE.parent / "questions/list_unseen.jsonl").open()]
    qd = {q["id"]: q for q in qs}
    Q = await vectors("list_unseen", [q["question"] for q in qs])
    fill = {r["qid"]: r for r in map(json.loads, (OUT / "search_rrf_fill_unseenset.jsonl").open())}
    keys = {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / "question_keys_unseenset.jsonl").open())}
    picks = L.picks_of("row_pick_unseenset")
    jobs, nolist, bad = [], [], []
    for q, qv in zip(qs, Q):
        i, f = q["id"], fill[q["id"]]
        top = list(f["top"])
        if f["section"]:
            pool[top[0]] = S.section_text((f["section"][0], f["section"][1], tuple(f["section"][2])), sections, item)
        base = {"qid": i, "set": "unseen", "guide": q["guide"], "topic": "list", "filter": q["filter"], "temperature": 0,
                "section": f["section"]}
        jobs.append({**base, "cond": "fill", "top": top})
        k = keys[i]
        found = L.filtered(rows, k)
        if found is None:
            nolist.append(i)
            continue
        if found:
            rank = np.argsort(-np.array([R[at[r["ref"]]] @ qv for r, _ in found]))
            pk = picks.get(i)
            if pk is None or pk["refs"] != [r["ref"] for r, _ in found]:
                bad.append(i)
                continue
            text, info = L.pick_passage(found, k, rank, set(pk["picked"]), True), {"rows": len(found), "picked": len(pk["picked"])}
        else:
            text, info = L.passage(found, k), {"rows": 0, "picked": 0}
        pool[f"pickfirst:{i}"] = text
        jobs.append({**base, "cond": "fill+pickfirst", "top": [f"pickfirst:{i}"] + top, "list": {"keys": k, **info}})
    est = sum(len(ANSWER_PROMPT.format(question=qd[b["qid"]]["question"], passages="\n\n".join(pool[x] for x in b["top"]))) for b in jobs)
    print(f"unseen set: {len(qs)} questions; answers to give {len(jobs)} (fill {sum(b['cond'] == 'fill' for b in jobs)}, fill+pickfirst "
          f"{sum(b['cond'] != 'fill' for b in jobs)}); no list (keeps its fill answer) {len(nolist)} {nolist}; 10s with a section "
          f"filled {sum(bool(fill[q['id']]['section']) for q in qs)}; picks not for today's list {bad}; prompts {est} characters (~{est // 4} tokens)")
    if dry or bad:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, qd[b["qid"]], b, pool, temperature=0) for b in jobs))
    (OUT / f"t0_unseen_{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in res))
    (OUT / f"{name}_passages.jsonl").write_text("".join(json.dumps({"qid": b["qid"], "cond": b["cond"], "text": pool[b["top"][0]]},
                                                                   ensure_ascii=False) + "\n" for b in jobs if b["cond"] != "fill"))
    print(f"errors: {sum(r['verdict'] == 'error' for r in res)}")
    unseen_summary(name)


def unseen_summary(name: str = "unseen") -> None:
    """The unseen set by condition, the owner's standing scoring rule applied (not for "none" questions; truth names from
    the EMC and Chubb drafts); a question with no list keeps its fill verdict for fill+pickfirst. Then each question, and,
    scoring only, the picks against the references by name."""
    import dyn_list as L
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_unseen.jsonl").open())}
    V, A, B = defaultdict(dict), defaultdict(dict), {}
    for r in map(json.loads, (OUT / f"t0_unseen_{name}.jsonl").open()):
        V[r["qid"]][r["cond"]], A[r["qid"]][r["cond"]] = r["verdict"], r.get("answer")
        if r["cond"] != "fill":
            B[r["qid"]] = r
    for i in V:
        if "fill+pickfirst" not in V[i]:
            V[i]["fill+pickfirst"], A[i]["fill+pickfirst"] = V[i]["fill"], A[i]["fill"]
        for c in UNSEEN_CONDS:
            if V[i][c] in ("partial", "wrong") and standing_rule(qs[i], qs[i]["answer"], A[i][c] or ""):
                print(f"  standing rule: {i:26} {c:15} judge {V[i][c]:>7} -> correct")
                V[i][c] = "correct"
    cnt = lambda c, ids: "/".join(str([V[q][c] for q in ids].count(x)) for x in ("correct", "partial", "wrong", "not_answered"))
    print(f"unseen set ({len(V)}), right / partial / wrong / not answered:")
    groups = {"ALL": list(V), "EMC": [q for q in V if "emc" in q], "Chubb": [q for q in V if "chubb" in q],
              "answer none": [q for q in V if qs[q]["filter"]["n"] == 0], "1-3 classes": [q for q in V if 1 <= qs[q]["filter"]["n"] <= 3],
              "4+ classes": [q for q in V if qs[q]["filter"]["n"] >= 4]}
    for g, ids in groups.items():
        if ids:
            print(f"  {g:12} n={len(ids):2}  " + " | ".join(f"{c} {cnt(c, ids)}" for c in UNSEEN_CONDS))
    g = sum(V[q]["fill+pickfirst"] == "correct" and V[q]["fill"] != "correct" for q in V)
    l = sum(V[q]["fill+pickfirst"] != "correct" and V[q]["fill"] == "correct" for q in V)
    print(f"  fill+pickfirst vs fill: right +{g} -{l}  p={sign(g, l):.3f}")
    for i in sorted(V):
        b = B.get(i)
        k = (b or {}).get("list", {}).get("keys") if b else None
        ks = "no list" if b is None else (f"rows {b['list']['rows']:3} picked {b['list']['picked']:3} | lines {k['lines']} levels "
                                         f"{k['levels']} own {[o['level'] for o in k['own_levels']]} sections {[s['section'] for s in k['sections']]}")
        print(f"    {i:26} n={qs[i]['filter']['n']:2}  fill {V[i]['fill']:8} +pickfirst {V[i]['fill+pickfirst']:8} {ks}")
    # scoring only: the picks against the references, by name
    picks = L.picks_of("row_pick_unseenset")
    label = {r["ref"]: r["label"].split(" | ")[0] for r in L.grid_rows(docs(PILOT))}
    tot = Counter()
    for i, pk in sorted(picks.items()):
        lists = ref_lists(qs[i]["answer"])
        if not lists:
            continue
        req, acc = lists
        listed, got = [label[r] for r in pk["refs"]], [label[r] for r in pk["picked"]]
        in_list = [x for x in req if any(_flat(y) == _flat(x) for y in listed)]
        hit = [x for x in in_list if any(_flat(y) == _flat(x) for y in got)]
        extra = [y for y in got if not any(_flat(y) == _flat(x) for x in req + acc)]
        tot.update(req=len(req), in_list=len(in_list), picked=len(hit), extra=len(extra))
        if len(in_list) < len(req) or len(hit) < len(in_list) or extra:
            print(f"    picks {i:26} required {len(req):2} in list {len(in_list):2} picked {len(hit):2} extra {len(extra):2}  "
                  f"not in list {[x[:40] for x in req if x not in in_list][:4]} missed {[x[:40] for x in in_list if x not in hit][:4]} "
                  f"extra {[x[:40] for x in extra][:4]}")
    print(f"picks vs references (by name): required {tot['req']}, in the list {tot['in_list']}, picked {tot['picked']}; "
          f"picked rows neither required nor acceptable {tot['extra']}")


HEAD_SHAPED = ("facts-penn_national-p70-q2",)  # the question the full heading path was shaped on (DYNAMIC_RULES.md)
HEAD_SETS = {"ls": (LS_NOW + ("t0_listset_pick.jsonl",), ("rrf+list", "rrf+pickfirst"), "list_questions.jsonl", "_listset"),
             "seg": (("t0_segset_seg.jsonl", "t0_segset_pick.jsonl"), ("rrf+seg", "rrf+seg+pickfirst"), "segment_questions.jsonl", "_segset")}


# A default's own list and segment answers carry forward when the next default becomes the base (owner, 2026-12-31:
# "yes make v15 the default"; the known limit in DYNAMIC_RULES "Default v14"). Earlier first; a later file wins.
BASE_CHAIN = {"v15": ("v14", "v15")}


def head_standing(base: str | None = None) -> dict[str, dict[str, dict]]:
    """The answers as they stand: 261 t0_DYN-fill (with a base, t0_DYN-<base>); list set rrf+pickfirst (rrf+list where
    it has none); segment set rrf+seg+pickfirst (rrf+seg where it has none), with a base its own list and segment
    files (and those of the defaults before it, BASE_CHAIN) laid over last; a later file wins for the same condition,
    as in picksummary."""
    st = {"261": {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{base or 'fill'}.jsonl").open())}, "ls": {}, "seg": {}}
    for w, (files, order, _, _) in HEAD_SETS.items():
        own = tuple(f"t0_{'listset' if w == 'ls' else 'segset'}_{b}.jsonl" for b in BASE_CHAIN.get(base, (base,))) if base else ()
        for fn in files + tuple(f for f in own if (OUT / f).exists()):
            for r in map(json.loads, (OUT / fn).open()):
                was = st[w].get(r["qid"])
                if r["cond"] in order and (was is None or order.index(r["cond"]) >= order.index(was["cond"])):
                    st[w][r["qid"]] = r
    return st


async def answer_head(variant: str = "out_v11h", name: str = "head", base: str | None = None, dry: bool = False,
                      keepbad: bool = False) -> None:
    """Full heading path (DYNAMIC_RULES.md, "Full heading path"; run the variant's search first). Each question of the
    261, the list set and the segment set whose shown text changes (its list passage as it stands, then the fill's 10
    as text, this run's against <variant>'s) answered again and judged at temperature 0 with <variant>'s 10; every
    other question keeps its answer and verdict as they stand (head_standing). Writes t0_DYN-<name>.jsonl (all 261),
    t0_listset_<name>.jsonl and t0_segset_<name>.jsonl (the changed only, standing condition), <name>_passages.jsonl.
    dry: checks and counts only. keepbad (B-titan, DYNAMIC_RULES.md A13 note, 2026-12-31): a question whose list passage
    cannot be looked up keeps its answer as it stands instead of stopping the run; they are printed."""
    import dyn_search as S
    V = HERE / variant

    def texts(folder):
        d = {g: json.loads((folder / f"{g}.json").read_text()) for g in PILOT}
        item = {x["ref"]: x for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
        secs = S.list_sections([c for g in PILOT for c in d[g]["chunks"]])
        return lambda r: S.section_text(S.section_key(item[r[8:]]), secs, item) if r.startswith("section:") else item[r]["text"]
    B0 = HERE / f"out_{base}" if base else OUT  # the base's texts and search (v11's when no base is given)
    def plain(x):  # a reading's own answers name its 10 as "<name>:<ref>" (v13's kept under v14 too): drop that name
        h, _, rest = x.partition(":")
        return rest if base and h not in PILOT and h != "section" and (rest.split(":")[0] in PILOT or rest.startswith("section:")) else x
    old_t, new_t = texts(B0), texts(V)
    lp = {}
    for fn in ("pick_passages.jsonl", "seg_passages.jsonl"):
        for r in map(json.loads, (OUT / fn).open()):
            lp[(r["cond"], r["qid"])] = r["text"]
    kind_cond = {("pickfirst", "261"): "DYN-pickfirst", ("pickfirst", "ls"): "rrf+pickfirst", ("pickfirst", "seg"): "rrf+seg+pickfirst",
                 ("seglist", "261"): "DYN-seg", ("seglist", "seg"): "rrf+seg"}
    fx = fixes()
    fixed = lambda q: {**q, "answer": fx[q["id"]]["answer"], "evidence": fx[q["id"]].get("evidence") or q["evidence"]} if q["id"] in fx else q
    qsets = {"261": (all_questions(), "")}
    for w, (_, _, qfile, suffix) in HEAD_SETS.items():
        qsets[w] = ([fixed(json.loads(l)) for l in (HERE.parent / "questions" / qfile).open()], suffix)
    st = head_standing(base)
    is_list = lambda x: x.split(":")[0] not in PILOT and not x.startswith("section:")
    jobs, bad, pool = [], [], {}
    for w, (qs, suffix) in qsets.items():
        a = {r["qid"]: r["top"] for r in map(json.loads, (B0 / f"search_rrf_fill{suffix}.jsonl").open())}
        b = {r["qid"]: r["top"] for r in map(json.loads, (V / f"search_rrf_fill{suffix}.jsonl").open())}
        for q in qs:
            i, r = q["id"], st[w].get(q["id"])
            if r is None:
                bad.append((w, i, "no standing answer"))
                continue
            top = [plain(x) for x in r["top"]]  # a base's own answers name its 10 as "<base>:<ref>"
            lists = [x for x in top if is_list(x)]
            if [x for x in top if not is_list(x)] != a[i]:
                bad.append((w, i, "standing 10 is not this run's fill 10"))
                continue
            if [old_t(x) for x in a[i]] == [new_t(x) for x in b[i]]:
                continue  # the list passage does not change either: nothing shown changes
            ltext = []
            for x in lists:
                t = lp.get((kind_cond.get((x.split(":")[0], w)), i))
                if t is None:
                    bad.append((w, i, f"list passage {x} not on file"))
                ltext.append(t)
            if None in ltext:
                continue
            for x, t in zip(lists, ltext):
                pool[x] = t
            for x in b[i]:
                pool[f"{name}:{x}"] = new_t(x)
            rec0 = {k2: r[k2] for k2 in ("qid", "set", "guide", "topic", "filter", "list") if k2 in r}
            jobs.append((w, q, {**rec0, "cond": f"DYN-{name}" if w == "261" else r["cond"], "temperature": 0,
                                "top": lists + [f"{name}:{x}" for x in b[i]], "standing": r["cond"]}))
    for w in qsets:
        print(f"{w}: answer again {sum(j[0] == w for j in jobs)}")
    est = sum(len(ANSWER_PROMPT.format(question=q["question"], passages="\n\n".join(pool[x] for x in b["top"]))) for _, q, b in jobs)
    print(f"answer prompts {est} characters (~{est // 4} tokens); {'kept as they stand' if keepbad else 'stopped'}: {len(bad)} {bad[:5]}")
    if dry or (bad and not keepbad):
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        res = await asyncio.gather(*(one(client, sem, q, b, pool, temperature=0) for _, q, b in jobs))
    got = {(w, b["qid"]): r for (w, _, b), r in zip(jobs, res)}
    wr = lambda f, rs: (OUT / f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    wr(f"t0_DYN-{name}.jsonl", [got.get(("261", i)) or {**r, "cond": f"DYN-{name}"} for i, r in st["261"].items()])
    wr(f"t0_listset_{name}.jsonl", [r for (w, _, _), r in zip(jobs, res) if w == "ls"])
    wr(f"t0_segset_{name}.jsonl", [r for (w, _, _), r in zip(jobs, res) if w == "seg"])
    wr(f"{name}_passages.jsonl", [{"qid": b["qid"], "set": w, "text": "\n\n".join(pool[x] for x in b["top"] if x.startswith(f"{name}:"))}
                                  for w, _, b in jobs])
    print(f"errors: {sum(r['verdict'] == 'error' for r in res)}")
    head_summary(name, base)


def head_summary(name: str = "head", base: str | None = None) -> None:
    """Full heading path against the answers as they stand: the 261 (all, the changed, the question the change was
    shaped on apart from the others; searchsummary's comparison and G6), then the list set and segment set (standing
    scoring rule applied to old and new alike)."""
    st = head_standing(base)
    sv = {i: r["verdict"] for i, r in st["261"].items()}
    new = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_DYN-{name}.jsonl").open())}
    nv = {i: r["verdict"] for i, r in new.items()}
    changed = [i for i, r in new.items() if r.get("top") and any(x.startswith(f"{name}:") for x in r["top"])]
    cnt = lambda V, ids: "/".join(str([V[i] for i in ids].count(x)) for x in ("correct", "partial", "wrong"))
    print(f"261 right/partial/wrong: as it stands ({base or 'fill'}) {cnt(sv, list(sv))}  {name} {cnt(nv, list(sv))}; errors {list(nv.values()).count('error')}")
    for label, ids in (("changed", changed), ("shaped on", [i for i in changed if i in HEAD_SHAPED]),
                       ("other", [i for i in changed if i not in HEAD_SHAPED])):
        g = sum(nv[i] == "correct" and sv[i] != "correct" for i in ids)
        l = sum(nv[i] != "correct" and sv[i] == "correct" for i in ids)
        w = sum(nv[i] == "wrong" for i in ids) - sum(sv[i] == "wrong" for i in ids)
        print(f"  {label:9} n={len(ids):2}  {base or 'fill'} {cnt(sv, ids)}  {name} {cnt(nv, ids)}  right +{g} -{l} p={sign(g, l):.3f}  wrong {w:+d}")
    for i in sorted(changed, key=lambda i: (i not in HEAD_SHAPED, i)):
        if nv[i] != sv[i]:
            print(f"    {i:36} {'shaped ' if i in HEAD_SHAPED else ''}{sv[i]:>8} -> {nv[i]:8} {(new[i].get('reason') or '')[:150]}")
    search_summary(name, FILL_BATCHES)
    fx = fixes()
    for w, (_, _, qfile, _) in HEAD_SETS.items():
        qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions" / qfile).open())}
        nw = {r["qid"]: r for r in map(json.loads, (OUT / f"t0_{'listset' if w == 'ls' else 'segset'}_{name}.jsonl").open())}

        def verdict(r):
            ref = (fx.get(r["qid"]) or qs[r["qid"]])["answer"]
            return "correct" if r["verdict"] in ("partial", "wrong") and standing_rule(qs[r["qid"]], ref, r.get("answer") or "") else r["verdict"]
        old = {i: verdict(r) for i, r in st[w].items()}
        now = {**old, **{i: verdict(r) for i, r in nw.items()}}
        g = sum(now[i] == "correct" and old[i] != "correct" for i in nw)
        l = sum(now[i] != "correct" and old[i] == "correct" for i in nw)
        print(f"{'list set' if w == 'ls' else 'segment set'} ({len(old)}): as it stands {cnt(old, list(old))}  {name} {cnt(now, list(old))}; "
              f"answered again {len(nw)}, right +{g} -{l}")
        for i in sorted(nw):
            print(f"    {i:26} {st[w][i]['cond']:18} {old[i]:>8} -> {now[i]:8} {(nw[i].get('reason') or '')[:140]}")


async def answer_listset() -> None:
    qs, pool, base, extra = await listset_build()
    print(f"{len(qs)} list questions; {len(extra)} get a list passage")
    by_id = {q["id"]: q for q in qs}
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(one(client, sem, by_id[b["qid"]], b, pool, temperature=0) for b in base + extra))
    have = {r["qid"] for r in out if r["cond"] == "rrf+list"}
    out += [{**r, "cond": "rrf+list", "list": None} for r in out if r["cond"] == "rrf" and r["qid"] not in have]
    (OUT / "t0_listset.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    (OUT / "listset_passages.jsonl").write_text("".join(json.dumps({"qid": b["qid"], "text": pool[b["top"][0]]}, ensure_ascii=False) + "\n" for b in extra))
    listset_summary()


async def rejudge_listset(batch: str) -> None:
    """The list set's stored answers (both conditions) to the questions whose reference was corrected in `batch`,
    judged again by the same judge at temperature 0 with the corrected reference and evidence. An owner verdict
    recorded on the fix is applied after the judge (the judge's own verdict is kept as judge_verdict)."""
    fx = {k: v for k, v in fixes().items() if v.get("batch") == batch}
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open())}
    rows = [r for r in map(json.loads, (OUT / "t0_listset.jsonl").open()) if r["qid"] in fx]
    sem = asyncio.Semaphore(6)

    async def judge(client, r):
        q, f = qs[r["qid"]], fx[r["qid"]]
        async with sem:
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], f["answer"], f.get("evidence") or q["evidence"], r.get("answer"))}], 2000, 0)
        v = parse_json(j["text"])
        owner = (f.get("owner_verdict") or {}).get(r["cond"])
        return {**r, "verdict_before": r["verdict"], "judge_verdict": v.get("verdict"), "verdict": owner or v.get("verdict"),
                "by_owner": bool(owner), "reason": v.get("reason"), "batch": batch}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(judge(client, r) for r in rows))
    (OUT / f"t0_listset_rejudged_{batch}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    for r in sorted(out, key=lambda r: (r["qid"], r["cond"])):
        print(f"{r['qid']:24} {r['cond']:9} {r['verdict_before']:>8} -> {r['judge_verdict']}"
              f"{'  (owner: ' + r['verdict'] + ')' if r['by_owner'] else ''}")
    listset_summary(batch)


def opens_not_stated(a: str | None) -> bool:
    """The answer opens with "Not stated" and goes on (an answer that is only that sentence has nothing else to judge)."""
    a = (a or "").strip()
    return bool(re.match(r"\W*not stated", a, re.I)) and not re.fullmatch(r"\W*not stated in the passages\.?\W*", a, re.I)


async def rejudge_ns(batch: str = "ns", name: str = "v11") -> None:
    """Owner, 2026-12-22 (DYNAMIC_RULES.md, "Judge reads the whole answer"): every answer as it stands that opens with
    "Not stated" and goes on, in every condition alike (261: T, PFh, DYN-<name>; list set: rrf, rrf+list), judged again
    with judge_text at temperature 0, references as corrected; a row's owner verdict stays. Writes t0_rejudged_<batch>.jsonl
    (261) and t0_listset_<batch>.jsonl (list set)."""
    qs = {q["id"]: q for q in all_questions()}
    fx = fixes()
    for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open()):
        f = fx.get(q["id"])
        qs[q["id"]] = {**q, "answer": f["answer"], "evidence": f.get("evidence") or q["evidence"]} if f else q
    cur, ls = {}, {}
    for c in ("T", "PFh"):
        for r in map(json.loads, (OUT / f"t0_{c}.jsonl").open()):
            cur[(r["qid"], c)] = r
    for b in ("v10-13", "tp-11"):
        for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
            if r["cond"] in ("T", "PFh"):
                cur[(r["qid"], r["cond"])] = r
    for r in map(json.loads, (OUT / f"t0_DYN-{name}.jsonl").open()):
        cur[(r["qid"], f"DYN-{name}")] = r
    for fn in ("t0_listset.jsonl", "t0_listset_rejudged_list-10.jsonl", f"t0_listset_{name}.jsonl"):
        for r in map(json.loads, (OUT / fn).open()):
            ls[(r["qid"], r["cond"])] = r
    rows = [("261", r) for r in cur.values() if opens_not_stated(r.get("answer"))] + \
           [("ls", r) for r in ls.values() if opens_not_stated(r.get("answer"))]
    print("to judge again:", dict(Counter((w, r["cond"]) for w, r in rows)))
    sem = asyncio.Semaphore(6)

    async def judge(client, r):
        q = qs[r["qid"]]
        ref = q.get("answer") or f'The page says: "{q["evidence"]}"'
        async with sem:
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], ref, q["evidence"], r.get("answer"))}], 2000, 0)
        v = parse_json(j["text"]).get("verdict")
        return {**r, "verdict_before": r["verdict"], "judge_verdict": v, "verdict": r["verdict"] if r.get("by_owner") else v,
                "reason": parse_json(j["text"]).get("reason"), "batch": batch, "judge": P.version("judge")}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(judge(client, r) for _, r in rows))
    w = lambda fn, rs: (OUT / fn).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs))
    w(f"t0_rejudged_{batch}.jsonl", [r for (wh, _), r in zip(rows, out) if wh == "261"])
    w(f"t0_listset_{batch}.jsonl", [r for (wh, _), r in zip(rows, out) if wh == "ls"])
    for r in sorted(out, key=lambda r: (r["qid"], r["cond"])):
        print(f"  {r['qid']:30} {r['cond']:9} {r['verdict_before']:>12} -> {r['judge_verdict']}{'  (owner verdict kept)' if r.get('by_owner') else ''}")
    search_summary(name, ("v10-13", "tp-11", batch))
    listset_summary("list-10", name, batch)


async def rejudge_listset_now(batch: str, *layers: str) -> None:
    """The list set's answers as they stand now (t0_listset.jsonl, then t0_listset_<layer>.jsonl for each layer, default
    rejudged_list-10 v11 ns cut-1 seg cut-2 pick: the state since the row pick, owner 2026-12-23), for the questions whose reference was corrected in `batch`, judged again (judge_text,
    temperature 0) with the corrected reference; an owner verdict on the fix is applied after the judge. Writes
    t0_listset_<batch>.jsonl, to lay over last (`listsetsummary list-10 v11 ns <batch>`)."""
    layers = layers or ("rejudged_list-10", "v11", "ns", "cut-1", "seg", "cut-2", "pick")  # pick: rrf+pick(first), the default since 2026-12-23
    fx = {k: v for k, v in fixes().items() if v.get("batch") == batch}
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open())}
    cur = {}
    for fn in ("t0_listset.jsonl",) + tuple(f"t0_listset_{x}.jsonl" for x in layers):
        for r in map(json.loads, (OUT / fn).open()):
            if r["qid"] in fx:
                cur[(r["qid"], r["cond"])] = r
    sem = asyncio.Semaphore(6)

    async def judge(client, r):
        q, f = qs[r["qid"]], fx[r["qid"]]
        async with sem:
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], f["answer"], f.get("evidence") or q["evidence"], r.get("answer"))}], 2000, 0)
        v = parse_json(j["text"])
        owner = (f.get("owner_verdict") or {}).get(r["cond"])
        return {**r, "verdict_before": r["verdict"], "judge_verdict": v.get("verdict"), "verdict": owner or v.get("verdict"),
                "by_owner": bool(owner), "reason": v.get("reason"), "batch": batch}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(judge(client, r) for r in cur.values()))
    (OUT / f"t0_listset_{batch}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    for r in sorted(out, key=lambda r: (r["qid"], r["cond"])):
        print(f"  {r['qid']:24} {r['cond']:9} {r['verdict_before']:>8} -> {r['judge_verdict']}  {r['reason'][:150]}")
    listset_summary("list-10", *[x for x in layers if x not in ("rejudged_list-10", "pick")], batch)
    if "pick" in layers:
        pick_summary("pick", batch)


def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", html.unescape(s or "").lower())


def ref_lists(ref: str) -> tuple[list[str], list[str]] | None:
    """A list-set reference's required and also-acceptable class names ("N class(es): a; b. Also acceptable ...: c.
    Naming all ..."). None when it is not that shape or the count does not match."""
    m = re.match(r"\s*(\d+) class\(es\): (.*)", html.unescape(ref or ""), re.S)
    if not m:
        return None
    body = m.group(2)
    req = [x.strip() for x in re.split(r"\. Also acceptable|\. Naming all", body, maxsplit=1)[0].split("; ") if x.strip()]
    a = re.search(r"Also acceptable[^:]*: (.*?)\. Naming all", body, re.S)
    acc = [x.strip() for x in a.group(1).split("; ") if x.strip()] if a else []
    return (req, acc) if len(req) == int(m.group(1)) else None


_TRUTH: dict[str, list[str]] = {}
TRUTH_KEY = {"penn_national": "penn", "amtrust_bop": "amtrust", "emc_countrywide": "emc", "chubb_sb_2024": "chubb"}
TRUTH_FILE = {"emc": "emc_truth_draft.psv", "chubb": "chubb_truth_draft.psv"}  # drafts from the page images (2026-12-29)


def truth_classes(carrier_key: str) -> list[str]:
    """Every class name in a carrier's truth grid (scoring only)."""
    if carrier_key not in _TRUTH:
        f = HERE.parent / TRUTH_FILE.get(carrier_key, f"{carrier_key}_truth.psv")
        _TRUTH[carrier_key] = sorted({p[0] for p in ([x for x in l.rstrip("\n").split("|") if x] for l in f.open()) if p})
    return _TRUTH[carrier_key]


def names_in(answer: str, names: list[str]) -> set[str]:
    """The names an answer names: a name counts where it appears outside a longer named name that contains it."""
    a = _flat(answer)
    hit = {n for n in names if _flat(n) and _flat(n) in a}
    out = set()
    for n in hit:
        inside = sum(a.count(_flat(b)) for b in hit if b != n and _flat(n) in _flat(b) and _flat(n) != _flat(b))
        if a.count(_flat(n)) > inside:
            out.add(n)
    return out


def standing_rule(q: dict, ref: str, answer: str) -> bool:
    """Owner, 2026-12-22 (standing; scoring only): a list-set answer that names every required class and no class
    outside the required and also-acceptable lists is correct, whatever the judge says. Not for "none" questions (an
    answer naming no class is not thereby "none"). Class names are checked against the carrier's truth grid; another
    class counts as named when its full name, or its main name (12+ letters, before ":", " - " or "("), is in the
    answer outside the allowed names. Any doubt leaves the judge's verdict."""
    lists = ref_lists(ref)
    if not lists or not q["filter"]["n"]:
        return False
    req, acc = lists
    key = TRUTH_KEY.get(q.get("guide"), "penn" if "penn" in q["id"] else "amtrust")
    allowed = {_flat(x) for x in req + acc}
    have = {_flat(x) for x in names_in(answer, truth_classes(key) + req + acc)}
    if not all(_flat(x) in have for x in req):
        return False
    # any other class named, in full or by its main name (before ":", " - " or "("), once the allowed names are blanked
    rest = _flat(answer)
    for x in sorted(allowed, key=len, reverse=True):
        rest = rest.replace(x, "|")
    for t in truth_classes(key):
        if _flat(t) in allowed:
            continue
        head = _flat(re.split(r":|\s[-–]\s|\(", html.unescape(t))[0])
        if _flat(t) in rest or (len(head) >= 12 and head in rest):
            return False
    return True


def listset_summary(batch: str | None = None, *also: str) -> None:
    """The list set by group. batch: lay the re-judged answers of that reference batch over the stored ones; also:
    further answer files t0_listset_<name>.jsonl laid over after it (e.g. note2, the empty lists answered again).
    The owner's standing rule (standing_rule) is applied last to the answers that stand; overrides are printed."""
    rows = [json.loads(l) for l in (OUT / "t0_listset.jsonl").open()]
    V = defaultdict(dict)
    A = defaultdict(dict)
    F = {}
    for r in rows:
        V[r["qid"]][r["cond"]], A[r["qid"]][r["cond"]] = r["verdict"], r.get("answer")
        F[r["qid"]] = r["filter"]
    if batch:
        for r in map(json.loads, (OUT / f"t0_listset_rejudged_{batch}.jsonl").open()):
            V[r["qid"]][r["cond"]], A[r["qid"]][r["cond"]] = r["verdict"], r.get("answer")
    for name in also:
        for r in map(json.loads, (OUT / f"t0_listset_{name}.jsonl").open()):
            V[r["qid"]][r["cond"]], A[r["qid"]][r["cond"]] = r["verdict"], r.get("answer")
    fx = fixes()
    qs = {q["id"]: q for q in map(json.loads, (HERE.parent / "questions/list_questions.jsonl").open())}
    for qid in sorted(V):
        ref = (fx.get(qid) or qs[qid])["answer"]
        for c in ("rrf", "rrf+list"):
            if V[qid].get(c) in ("partial", "wrong") and standing_rule(qs[qid], ref, A[qid].get(c) or ""):
                print(f"  standing rule: {qid:24} {c:9} judge {V[qid][c]:>7} -> correct")
                V[qid][c] = "correct"
    print("errors:", sum(r["verdict"] == "error" for r in rows))
    groups = {"ALL": list(V), "Penn": [q for q in V if "penn" in q], "AmTrust": [q for q in V if "amtrust" in q],
              "answer none": [q for q in V if F[q]["n"] == 0], "1-3 classes": [q for q in V if 1 <= F[q]["n"] <= 3],
              "4-15 classes": [q for q in V if F[q]["n"] >= 4]}
    for name, ids in groups.items():
        cells = []
        for c in ("rrf", "rrf+list"):
            vs = [V[q].get(c) for q in ids]
            cells.append(f"{c} right {vs.count('correct'):2} partial {vs.count('partial'):2} wrong {vs.count('wrong'):2} not_answered {vs.count('not_answered'):2}")
        print(f"{name:12} n={len(ids):2}  " + " | ".join(cells))
    g = sum(V[q]["rrf+list"] == "correct" and V[q]["rrf"] != "correct" for q in V)
    l = sum(V[q]["rrf+list"] != "correct" and V[q]["rrf"] == "correct" for q in V)
    print(f"rrf+list vs rrf: right +{g} -{l}  p={sign(g, l):.3f}")


def search_summary(variant: str, batches: tuple[str, ...] = ("v10-13", "tp-11")) -> None:
    """The search variant against v10 as re-judged (both batches, owner verdict included), T and PFh likewise."""
    V, S = defaultdict(dict), {}
    for cond in ("T", "PFh", "DYN"):
        for r in map(json.loads, (OUT / f"t0_{cond}.jsonl").open()):
            V[r["qid"]][cond] = r["verdict"]
            S[r["qid"]] = r["set"]
    for b in batches:
        for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
            V[r["qid"]][r["cond"]] = r["verdict"]
    new = f"DYN-{variant}"
    for r in map(json.loads, (OUT / f"t0_{new}.jsonl").open()):
        V[r["qid"]][new] = r["verdict"]
    for b in batches:  # a batch that re-judged this variant's own answers (e.g. ns) is laid over them
        for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
            if r["cond"] == new:
                V[r["qid"]][new] = r["verdict"]
    conds = ("T", "PFh", "DYN", new)
    print("errors:", {c: sum(V[q].get(c) == "error" for q in V) for c in conds})
    for s in ["facts", "checklist", "old", "ALL"]:
        ids = [q for q in V if s == "ALL" or S[q] == s]
        cells = [f"{c} {100 * [V[q].get(c) for q in ids].count('correct') / len(ids):5.1f}/"
                 f"{100 * [V[q].get(c) for q in ids].count('wrong') / len(ids):4.1f}" for c in conds]
        print(f"{s:10} n={len(ids):3}  " + "  ".join(cells))
    ids = list(V)
    for a, b in ((new, "DYN"), (new, "PFh"), (new, "T")):
        g = sum(V[q].get(a) == "correct" and V[q].get(b) != "correct" for q in ids)
        l = sum(V[q].get(a) != "correct" and V[q].get(b) == "correct" for q in ids)
        print(f"  {a} vs {b}: +{g} -{l}  p={sign(g, l):.3f}")
    n = len(ids)
    pc = 100 * sum(V[q][new] == "correct" for q in ids) / n
    pw = 100 * sum(V[q][new] == "wrong" for q in ids) / n
    print(f"G6 at temperature 0 {'PASS' if pc >= 66.0 and pw <= 11.0 else 'FAIL'}: correct {pc:.1f} (bar 66.0), wrong {pw:.1f} (bar 11.0)")
    moved = Counter((V[q]["DYN"], V[q][new]) for q in ids if V[q]["DYN"] != V[q][new])
    print("moved (v10 -> new):", dict(sorted(moved.items(), key=lambda kv: -kv[1])))


def fixes() -> dict:
    f = HERE.parent / "questions/reference_fixes.jsonl"
    return {x["id"]: x for x in map(json.loads, f.open())} if f.exists() else {}


def all_questions() -> list[dict]:
    """The checklist and old sets (fixes applied by load_questions) and the facts set, with the same fixes applied
    (the facts set had no fix before the v10 batch)."""
    fx = fixes()
    facts = [json.loads(l) for l in (HERE.parent / "questions/facts.jsonl").open()]
    for q in facts:
        if q["id"] in fx:
            q["answer"], q["reference_fixed"] = fx[q["id"]]["answer"], fx[q["id"]]["fixed"]
    return load_questions() + facts


async def rejudge_t0(batch: str, *variants: str) -> None:
    """The temperature-0 answers of T, PFh and DYN to the questions whose reference was corrected in `batch`, judged
    again by the same judge at temperature 0 with the corrected reference; variants: also the answers of
    t0_DYN-<variant>.jsonl as they stand (e.g. pickfirst, 2026-12-28). An owner verdict recorded on the fix is
    applied after the judge (the judge's own verdict is kept as judge_verdict)."""
    fx = {k: v for k, v in fixes().items() if v.get("batch") == batch}
    qs = {q["id"]: q for q in all_questions()}
    rows = [r for c in ("T", "PFh", "DYN") + tuple(f"DYN-{v}" for v in variants)
            for r in map(json.loads, (OUT / f"t0_{c}.jsonl").open()) if r["qid"] in fx]
    sem = asyncio.Semaphore(6)

    async def judge(client, r):
        q = qs[r["qid"]]
        async with sem:
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], q["answer"], q["evidence"], r.get("answer"))}], 2000, 0)
        v = parse_json(j["text"])
        owner = (fx[r["qid"]].get("owner_verdict") or {}).get(r["cond"])
        return {**r, "verdict_before": r["verdict"], "judge_verdict": v.get("verdict"), "verdict": owner or v.get("verdict"),
                "by_owner": bool(owner), "reason": v.get("reason"), "batch": batch}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(judge(client, r) for r in rows))
    (OUT / f"t0_rejudged_{batch}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    for r in sorted(out, key=lambda r: (r["qid"], r["cond"])):
        print(f"{r['qid']:30} {r['cond']:13} {r['verdict_before']:>12} -> {r['judge_verdict']}{'  (owner: ' + r['verdict'] + ')' if r['by_owner'] else ''}")


def baselines() -> list[dict]:
    """Today's dev (T) and the pilot (PFh), as stored; verdicts re-judged on corrected references replace theirs."""
    old = [json.loads(l) for l in (HERE.parent / "results/haiku_answers.jsonl").open() if json.loads(l)["cond"] == "PFh"]
    old += [json.loads(l) for l in (HERE.parent / "results/facts_answers.jsonl").open() if json.loads(l)["cond"] == "T"]
    f = OUT / "rejudged.jsonl"
    if f.exists():
        new = {(r["qid"], r["cond"]): r for r in map(json.loads, f.open()) if r["cond"] in ("T", "PFh")}
        old = [new.get((r["qid"], r["cond"]), r) for r in old]
    return old


async def rejudge() -> None:
    """The stored answers of T, PFh and the first v3 run to the questions whose reference was corrected, judged
    again by the same judge with the corrected reference (DYNAMIC_RULES.md, corrected question references)."""
    qs = {q["id"]: q for q in load_questions() if q.get("reference_fixed")}
    rows = [r for r in baselines() if r["qid"] in qs]
    first = OUT / "answers_before_reference_fix.jsonl"
    rows += [dict(r, cond="DYN-first") for r in map(json.loads, first.open()) if r["qid"] in qs] if first.exists() else []
    sem = asyncio.Semaphore(6)

    async def judge(client, r):
        q = qs[r["qid"]]
        async with sem:
            j = await call(client, JUDGE, [{"role": "user", "content": judge_text(q["question"], q["answer"], q["evidence"], r.get("answer"))}], 2000)
        v = parse_json(j["text"])
        return {**r, "verdict_before": r["verdict"], "verdict": v.get("verdict"), "reason": v.get("reason"), "reference_fixed": q["reference_fixed"]}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(judge(client, r) for r in rows))
    (OUT / "rejudged.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    for r in out:
        print(f"{r['cond']:9} {r['qid']:22} {r['verdict_before']:>12} -> {r['verdict']}")


def summarize(rows: list[dict]) -> None:
    old = baselines()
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
    v1_cache = HERE / "out" / "dev_chunks.jsonl"  # the same read-only dev rows the v1 showcase used
    if not cache.exists() and v1_cache.exists() and TAG != "v1":
        OUT.mkdir(exist_ok=True)
        shutil.copy(v1_cache, cache)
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
    md = [f"# Showcase ({TAG}): filtered search, dev today vs the dynamic reader", "",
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
            lim = sum(1 for it, l in zip(items, labs) if x["state"] and x["state"] in (it.get("limited") or []) and l != "out")
            if lim:
                md.append(f"  (of these, {lim} carry the note \"limited in {x['state']}\": shown, never filtered out)")
            for i in top(mat, v, 4, ok):
                it = items[i]
                src = it.get("state_source", "dev")
                note = f"; limited in {x['state']}" if x["state"] and x["state"] in (it.get("limited") or []) else ""
                body = it["text"].replace("\n", " › ")[:260]
                md.append(f"- [{labs[i]}; states from {src}{note}] {it['guide']} p{it['page']}: {body}")
            if not ok.any():
                side = np.array([l.startswith("side") for l in labs])
                for i in top(mat, v, 2, side):
                    md.append(f"- side list [{labs[i]}] {items[i]['guide']} p{items[i]['page']}: {items[i]['text'].replace(chr(10), ' › ')[:200]}")
            md.append("")
    (OUT / "showcase.md").write_text("\n".join(md))
    print("\n".join(md))


# ---------- the answer test at temperature 0, all three conditions on their stored contexts ----------
def t0_inputs() -> tuple[dict, dict, dict]:
    """Questions (with corrected references), each condition's stored context, and the text pool it points into."""
    from answer import texts
    qs = {q["id"]: q for q in all_questions()}
    p = texts()
    facts = {f["ref"]: f["text"] for f in map(json.loads, (HERE.parent / "facts/haiku.jsonl").open())}
    d = docs(PILOT)
    dyn_pool = {x["ref"]: x["text"] for g in PILOT for x in d[g]["chunks"] + d[g]["params"]}
    rows = {"T": [r for r in map(json.loads, (HERE.parent / "results/facts_answers.jsonl").open()) if r["cond"] == "T"],
            "PFh": [r for r in map(json.loads, (HERE.parent / "results/haiku_answers.jsonl").open()) if r["cond"] == "PFh"],
            "DYN": [json.loads(l) for l in (OUT / "answers.jsonl").open()]}
    pools = {"T": p["today"], "PFh": {**p["haiku"], **facts}, "DYN": dyn_pool}
    return qs, rows, pools


async def t0(which: str) -> None:
    qs, rows, pools = t0_inputs()
    conds = ["T", "PFh", "DYN"] if which == "all" else [which]
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        for cond in conds:
            todo = rows["DYN"] if cond == "DYN_repeat" else rows[cond]
            if cond == "DYN_repeat":
                keep = set(sorted(r["qid"] for r in todo)[::5])
                todo = [r for r in todo if r["qid"] in keep]
            pool = pools["DYN" if cond == "DYN_repeat" else cond]
            base = [{k: r[k] for k in ("qid", "set", "guide", "topic", "top")} | {"cond": cond, "temperature": 0} for r in todo]
            out = await asyncio.gather(*(one(client, sem, qs[b["qid"]], b, pool, temperature=0) for b in base))
            (OUT / f"t0_{cond}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
            v = Counter(r["verdict"] for r in out)
            print(cond, len(out), dict(v))


def t0_summary(batch: str | None = None) -> None:
    """With a batch, verdicts re-judged on that batch's corrected references replace the stored ones."""
    V, S = defaultdict(dict), {}
    for cond in ("T", "PFh", "DYN"):
        for r in map(json.loads, (OUT / f"t0_{cond}.jsonl").open()):
            V[r["qid"]][cond] = r["verdict"]
            S[r["qid"]] = r["set"]
    for b in (batch or "").split(","):  # one batch or several, comma-separated
        if b:
            for r in map(json.loads, (OUT / f"t0_rejudged_{b}.jsonl").open()):
                V[r["qid"]][r["cond"]] = r["verdict"]
    print("errors:", {c: sum(V[q].get(c) == "error" for q in V) for c in ("T", "PFh", "DYN")})
    for s in ["facts", "checklist", "old", "ALL"]:
        ids = [q for q in V if s == "ALL" or S[q] == s]
        cells = []
        for c in ("T", "PFh", "DYN"):
            vs = [V[q].get(c) for q in ids]
            cells.append(f"{c} {100 * vs.count('correct') / len(ids):5.1f}/{100 * vs.count('wrong') / len(ids):4.1f}")
        print(f"{s:10} n={len(ids):3}  " + "  ".join(cells))
    ids = list(V)
    for a, b in (("DYN", "PFh"), ("DYN", "T"), ("PFh", "T")):
        g = sum(V[q].get(a) == "correct" and V[q].get(b) != "correct" for q in ids)
        l = sum(V[q].get(a) != "correct" and V[q].get(b) == "correct" for q in ids)
        print(f"  {a} vs {b}: +{g} -{l}  p={sign(g, l):.3f}")
    n = len(ids)
    pc = 100 * sum(V[q]["DYN"] == "correct" for q in ids) / n
    pw = 100 * sum(V[q]["DYN"] == "wrong" for q in ids) / n
    print(f"G6 at temperature 0 {'PASS' if pc >= 66.0 and pw <= 11.0 else 'FAIL'}: correct {pc:.1f} (bar 66.0), wrong {pw:.1f} (bar 11.0)")
    f = OUT / "t0_DYN_repeat.jsonl"
    if f.exists():
        rep = {r["qid"]: r for r in map(json.loads, f.open())}
        same_v = sum(V[q]["DYN"] == rep[q]["verdict"] for q in rep)
        first = {r["qid"]: r for r in map(json.loads, (OUT / "t0_DYN.jsonl").open())}
        same_a = sum(first[q]["answer"] == rep[q]["answer"] for q in rep)
        print(f"repeat check (DYN, temperature 0, {len(rep)} questions): same verdict {same_v}, same answer text {same_a}")


if __name__ == "__main__":
    step = sys.argv[1]
    if step == "answer":
        asyncio.run(answer(0 if len(sys.argv) > 2 and sys.argv[2] == "t0" else None))
    elif step == "t0":
        asyncio.run(t0(sys.argv[2] if len(sys.argv) > 2 else "all"))
    elif step == "t0summary":
        t0_summary(sys.argv[2] if len(sys.argv) > 2 else None)
    elif step == "answer_search":
        asyncio.run(answer_search(sys.argv[2]))
    elif step == "answer_list":
        asyncio.run(answer_list())
    elif step == "answer_listset":
        asyncio.run(answer_listset())
    elif step == "listsetsummary":
        listset_summary(*(a or None for a in sys.argv[2:3]), *sys.argv[3:])
    elif step == "answer_own":
        asyncio.run(answer_own(*sys.argv[2:5]))
    elif step == "rejudge_listset_now":
        asyncio.run(rejudge_listset_now(*sys.argv[2:]))
    elif step == "rejudge_ns":
        asyncio.run(rejudge_ns(*sys.argv[2:4]))
    elif step == "answer_reread":
        asyncio.run(answer_reread(*[a for a in sys.argv[2:5] if a != "dry"], dry="dry" in sys.argv[2:]))
    elif step == "answer_seg":
        asyncio.run(answer_seg(*[a for a in sys.argv[2:4] if a != "dry"], dry="dry" in sys.argv[2:]))
    elif step == "segsummary":
        segset_summary(*sys.argv[2:3])
    elif step == "answer_pick":
        asyncio.run(answer_pick(*[x for x in sys.argv[2:4] if x != "dry"], dry="dry" in sys.argv[2:]))
    elif step == "answer_fill":
        asyncio.run(answer_fill(*[x for x in sys.argv[2:4] if x != "dry"], dry="dry" in sys.argv[2:]))
    elif step == "fillsummary":
        fill_summary(*sys.argv[2:3])
    elif step == "answer_head":
        asyncio.run(answer_head(*[x for x in sys.argv[2:] if x not in ("dry", "keepbad")][:3], dry="dry" in sys.argv[2:],
                                keepbad="keepbad" in sys.argv[2:]))
    elif step == "headsummary":
        head_summary(*sys.argv[2:4])
    elif step == "answer_unseen":
        asyncio.run(answer_unseen(*[x for x in sys.argv[2:3] if x != "dry"], dry="dry" in sys.argv[2:]))
    elif step == "unseensummary":
        unseen_summary(*sys.argv[2:3])
    elif step == "picksummary":
        pick_summary(*sys.argv[2:])
    elif step == "answer_listset_empty":
        asyncio.run(answer_listset_empty(*sys.argv[2:3]))
    elif step == "rejudge_listset":
        asyncio.run(rejudge_listset(sys.argv[2]))
    elif step == "searchsummary":
        search_summary(sys.argv[2])
    elif step == "rejudge_t0":
        asyncio.run(rejudge_t0(*sys.argv[2:]))
    elif step == "rejudge":
        asyncio.run(rejudge())
    elif step == "summary":
        summarize([json.loads(l) for l in (OUT / "answers.jsonl").open()])
    elif step == "types":
        asyncio.run(types())
    elif step == "showcase":
        asyncio.run(showcase())
