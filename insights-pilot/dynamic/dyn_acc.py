"""After-merge accuracy test (DYNAMIC_RULES.md, "After-merge accuracy test"): another pipeline's shown context,
answered and judged with the shared yardstick, and compared with track B's standing answers. No word list, nothing
about any one carrier: the passages are whatever the arm showed.

  ../.venv/bin/python dyn_acc.py questions <out.jsonl>     the 337 questions (261, list, segment, unseen sets) for the
                                                            context harness (insights-pilot/after_merge/acc_context.py)
  PILOT_URL=http://127.0.0.1:4003 DYN_TAG=v11 ../.venv/bin/python dyn_acc.py answer <contexts.jsonl> <name> [dry] [cap=USD]
        each context's passages, in the arm's own order, answered (Sonnet 4.6, temperature 0, the pilot's answer
        prompt) and judged (Kimi K2.5, prompts/judge.txt, references as corrected); appends out_v11/t0_ctx_<name>.jsonl
        in batches, skips what is already answered, stops once the spend since its start passes cap. dry: counts and
        an estimate only, no call.
  DYN_TAG=v11 ../.venv/bin/python dyn_acc.py report <arm> [<arm> ...]
        B (v15 as it stands) and each arm: a context arm's name, or B+<name> for a pilot variant answered with
        answer_head (e.g. B+titan: t0_DYN-titan, its list and segment files over B's, out_v15titan's unseen file).
"""

import asyncio
import json
import os
import statistics
import sys
import time
from collections import Counter
from itertools import combinations

import httpx

import dyn_eval as E
from paths import HERE, OUT, TAG

QDIR = HERE.parent / "questions"
SETS = ("261", "ls", "seg", "unseen")
SPEND = HERE.parent / "runs/spend.jsonl"
BATCH = 30
KIND_COND = {("pickfirst", "261"): "DYN-pickfirst", ("pickfirst", "ls"): "rrf+pickfirst", ("pickfirst", "seg"): "rrf+seg+pickfirst",
             ("seglist", "261"): "DYN-seg", ("seglist", "seg"): "rrf+seg"}  # as in dyn_eval.answer_head


def questions() -> dict[tuple[str, str], dict]:
    """(set, qid) -> the question with its reference as corrected (the 261 as all_questions gives them; the list and
    segment sets with fixes applied as answer_head applies them; the unseen set as it is)."""
    fx = E.fixes()
    fixed = lambda q: {**q, "answer": fx[q["id"]]["answer"], "evidence": fx[q["id"]].get("evidence") or q["evidence"]} if q["id"] in fx else q
    out = {("261", q["id"]): q for q in E.all_questions()}
    for w, (_, _, qfile, _) in E.HEAD_SETS.items():
        for line in (QDIR / qfile).open():
            q = fixed(json.loads(line))
            out[(w, q["id"])] = q
    for line in (QDIR / "list_unseen.jsonl").open():
        q = json.loads(line)
        out[("unseen", q["id"])] = q
    return out


def scored(w: str, q: dict, r: dict) -> str:
    """The judge's verdict, with the owner's standing scoring rule for list, segment and unseen answers, alike for
    every arm (as head_summary and unseen_summary apply it)."""
    v = r.get("verdict") or "error"
    if w != "261" and v in ("partial", "wrong") and E.standing_rule(q, q["answer"], r.get("answer") or ""):
        return "correct"
    return v


def plain(x: str) -> str:
    """A reading's own answers name their 10 as "<name>:<ref>": drop that name (as answer_head does)."""
    h, _, rest = x.partition(":")
    return rest if h not in E.PILOT and h != "section" and (rest.split(":")[0] in E.PILOT or rest.startswith("section:")) else x


def is_list(x: str) -> bool:
    return x.split(":")[0] not in E.PILOT and not x.startswith("section:")


def b_records(variant: str | None = None) -> dict[tuple[str, str], dict]:
    """Track B's answers as they stand (v15: head_standing("v15"); the unseen set v14's fill+pickfirst, or fill where
    a question has no list). With a variant (answer_head name): its 261 file, its list and segment files over B's,
    and out_v15<variant>/t0_unseen_<variant>.jsonl over B's unseen answers when it exists."""
    st = E.head_standing("v15")
    rec = {(w, i): r for w in ("261", "ls", "seg") for i, r in st[w].items()}
    un: dict[str, dict] = {}
    for r in map(json.loads, (HERE / "out_v14" / "t0_unseen_v14.jsonl").open()):
        un.setdefault(r["qid"], {})[r["cond"]] = r
    for i, c in un.items():
        rec[("unseen", i)] = c.get("fill+pickfirst") or c["fill"]
    if variant:
        for r in map(json.loads, (OUT / f"t0_DYN-{variant}.jsonl").open()):
            rec[("261", r["qid"])] = r
        for w, fn in (("ls", f"t0_listset_{variant}.jsonl"), ("seg", f"t0_segset_{variant}.jsonl")):
            if (OUT / fn).exists():
                for r in map(json.loads, (OUT / fn).open()):
                    rec[(w, r["qid"])] = r
        f = HERE / f"out_v15{variant}" / f"t0_unseen_{variant}.jsonl"
        if f.exists():
            vu: dict[str, dict] = {}
            for r in map(json.loads, f.open()):
                vu.setdefault(r["qid"], {})[r["cond"]] = r
            for i, c in vu.items():
                rec[("unseen", i)] = c.get("fill+pickfirst") or c["fill"]
    return rec


def b_chars(rec: dict[tuple[str, str], dict]) -> dict[tuple[str, str], int]:
    """Characters track B shows a question: its fill 10 (out_v15) and its list passage as it stands."""
    import dyn_search as S
    V = HERE / "out_v15"
    d = {g: json.loads((V / f"{g}.json").read_text()) for g in E.PILOT}
    item = {x["ref"]: x for g in E.PILOT for x in d[g]["chunks"] + d[g]["params"]}
    secs = S.list_sections([c for g in E.PILOT for c in d[g]["chunks"]])
    txt = lambda r: S.section_text(S.section_key(item[r[8:]]), secs, item) if r.startswith("section:") else item[r]["text"]
    lp = {}
    for fn in ("pick_passages.jsonl", "seg_passages.jsonl"):
        for r in map(json.loads, (OUT / fn).open()):
            lp[(r["cond"], r["qid"])] = r["text"]
    for r in map(json.loads, (HERE / "out_v14" / "v14_passages.jsonl").open()):
        lp[("unseen:" + r["cond"], r["qid"])] = r["text"]
    out = {}
    for w, suf in zip(SETS, ("", "_listset", "_segset", "_unseenset")):
        for r in map(json.loads, (V / f"search_rrf_fill{suf}.jsonl").open()):
            n = sum(len(txt(x)) for x in r["top"])
            for x in (plain(y) for y in (rec.get((w, r["qid"])) or {}).get("top") or []):
                if is_list(x):
                    key = "unseen:" + rec[(w, r["qid"])]["cond"] if w == "unseen" else KIND_COND.get((x.split(":")[0], w))
                    n += len(lp.get((key, r["qid"])) or "")
            out[(w, r["qid"])] = n
    return out


def write_questions(path: str) -> None:
    Q = questions()
    with open(path, "w") as f:
        for (w, i), q in Q.items():
            f.write(json.dumps({"qid": i, "set": w, "question": q["question"]}, ensure_ascii=False) + "\n")
    print(f"{len(Q)} questions to {path}: " + ", ".join(f"{w} {sum(k[0] == w for k in Q)}" for w in SETS))


def spent_since(t: float) -> float:
    return sum(r["cost"] for r in map(json.loads, SPEND.open()) if r["at"] >= t) if SPEND.exists() else 0.0


async def answer(ctx_file: str, name: str, dry: bool = False, cap: float | None = None) -> None:
    if not dry and not os.environ.get("PILOT_URL", "").rstrip("/").endswith(":4003"):
        raise SystemExit("answers go through the eval proxy only: set PILOT_URL=http://127.0.0.1:4003")
    Q = questions()
    out = OUT / f"t0_ctx_{name}.jsonl"
    done = {(r["set"], r["qid"]) for r in map(json.loads, out.open()) if r.get("verdict") != "error"} if out.exists() else set()
    ctx = {(c["set"], c["qid"]): c for c in map(json.loads, open(ctx_file))}  # the last line for a question wins
    bad = [k for k, c in ctx.items() if c.get("route") == "error"]
    if bad:
        raise SystemExit(f"{len(bad)} contexts failed (e.g. {bad[:3]}): run acc_context.py again before answering")
    jobs, pool = [], {}
    for k, c in ctx.items():
        if k in done:
            continue
        refs = []
        for n, p in enumerate(c["passages"]):
            pool[f"{name}:{c['set']}:{c['qid']}:{n}"] = p
            refs.append(f"{name}:{c['set']}:{c['qid']}:{n}")
        jobs.append((Q[k], {"qid": c["qid"], "set": c["set"], "cond": f"ctx-{name}", "temperature": 0, "top": refs,
                            "route": c.get("route"), "chars": sum(map(len, c["passages"]))}))
    chars = sum(len(E.ANSWER_PROMPT.format(question=q["question"], passages="\n\n".join(f"[{n + 1}] {pool[r]}" for n, r in enumerate(b["top"]))))
                for q, b in jobs)
    est = chars / 4 * 3e-6 + len(jobs) * 0.0021  # input at about 4 characters a token, $3/M; about $0.0018 output + $0.0003 judge each
    print(f"{name}: {len(done)} answered, {len(jobs)} to answer ({', '.join(f'{w} {sum(b['set'] == w for _, b in jobs)}' for w in SETS)}); "
          f"prompts {chars} characters (~{chars // 4} tokens); estimate ${est:.2f} (rough)")
    if dry or not jobs:
        return
    t0, sem = time.time(), asyncio.Semaphore(10)
    async with httpx.AsyncClient() as client:
        for s in range(0, len(jobs), BATCH):
            part = jobs[s:s + BATCH]
            res = await asyncio.gather(*(E.one(client, sem, q, b, pool, temperature=0) for q, b in part))
            with out.open("a") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in res)
            cost = spent_since(t0)
            print(f"  {s + len(part)}/{len(jobs)} answered, errors {sum(r['verdict'] == 'error' for r in res)}, spent ${cost:.4f}")
            if cap is not None and cost > cap:
                print(f"stopped: spend ${cost:.4f} passed the cap ${cap:.2f}")
                return


def arm_records(arm: str) -> dict[tuple[str, str], dict]:
    if arm == "B":
        return b_records()
    if arm.startswith("B+"):
        return b_records(arm[2:])
    rec = {}
    for r in map(json.loads, (OUT / f"t0_ctx_{arm}.jsonl").open()):
        rec[(r["set"], r["qid"])] = r  # the last answer for a question wins (a retried error)
    return rec


def groups(Q: dict) -> dict[str, list[tuple[str, str]]]:
    import dyn_search as S
    from retrieve import OPS  # the repo ops folder the 261's old set was drawn from
    val = {json.loads(line)["id"] for line in open(f"{OPS}/eval_questions_validation.jsonl")}
    g: dict[str, list] = {"all 337": sorted(Q)}
    k261 = [k for k in Q if k[0] == "261"]
    g["261"] = k261
    g["261 dev"] = [k for k in k261 if S.split(k[1]) == "dev"]
    g["261 test"] = [k for k in k261 if S.split(k[1]) == "test"]
    for origin in ("checklist", "facts"):
        g[f"261 {origin}"] = [k for k in k261 if Q[k].get("set", "facts") == origin]
    g["261 old, repo dev"] = [k for k in k261 if Q[k].get("set") == "old" and k[1][4:] not in val]
    g["261 old, repo validation"] = [k for k in k261 if Q[k].get("set") == "old" and k[1][4:] in val]
    for w in SETS[1:]:
        g[w] = [k for k in Q if k[0] == w]
    return g


def report(*arms: str) -> None:
    if TAG != "v11":
        raise SystemExit("run under DYN_TAG=v11 (the answer records are in out_v11)")
    Q = questions()
    arms = ("B",) + tuple(a for a in arms if a != "B")
    recs = {a: arm_records(a) for a in arms}
    V = {a: {k: scored(k[0], Q[k], r) for k, r in recs[a].items() if k in Q} for a in arms}
    G = groups(Q)
    cnt = lambda a, ks: "/".join(str(sum(V[a].get(k) == x for k in ks)) for x in ("correct", "partial", "wrong"))
    print("right / partial / wrong" + "".join(f" | {a}" for a in arms))
    for gname, ks in G.items():
        missing = {a: sum(k not in V[a] for k in ks) for a in arms}
        print(f"{gname:26} n={len(ks):3}" + "".join(f" | {cnt(a, ks):>11}{f' ({missing[a]} missing)' if missing[a] else ''}" for a in arms))
    for a, b in combinations(arms, 2):
        print(f"\n{b} against {a}:")
        for gname in ("all 337", "261", "261 dev", "261 test", "ls", "seg", "unseen"):
            ks = [k for k in G[gname] if k in V[a] and k in V[b]]
            ra = {k for k in ks if V[a][k] == "correct"}
            rb = {k for k in ks if V[b][k] == "correct"}
            g, lost = len(rb - ra), len(ra - rb)
            w = sum(V[b][k] == "wrong" for k in ks) - sum(V[a][k] == "wrong" for k in ks)
            print(f"  {gname:9} n={len(ks):3}  right +{g} -{lost} p={E.sign(g, lost):.3f}  wrong {w:+d}  | both right {len(ra & rb)}, "
                  f"only {a} {len(ra - rb)}, only {b} {len(rb - ra)}, neither {len(ks) - len(ra | rb)}")
    print("\nroutes:" + "".join(f"\n  {a}: {dict(Counter(r.get('route') for r in recs[a].values()))}" for a in arms if a != "B" and not a.startswith("B+")))
    print("characters shown (median / mean):")
    for a in arms:
        ch = b_chars(recs[a]) if a == "B" or a.startswith("B+") else {k: r.get("chars") or 0 for k, r in recs[a].items()}
        vals = list(ch.values())
        print(f"  {a}: {statistics.median(vals):.0f} / {statistics.mean(vals):.0f} over {len(vals)} questions"
              f"{' (B+: shown text is B fill 10 as of out_v15; its own search not counted)' if a.startswith('B+') else ''}")


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:]
    if cmd == "questions":
        write_questions(rest[0])
    elif cmd == "answer":
        cap = next((float(x[4:]) for x in rest if x.startswith("cap=")), None)
        asyncio.run(answer(rest[0], rest[1], dry="dry" in rest, cap=cap))
    elif cmd == "report":
        report(*rest)
    else:
        raise SystemExit(__doc__)
