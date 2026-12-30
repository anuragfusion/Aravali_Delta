"""Dynamic reader, search side: a filtered list for questions that ask for a set of rows (step 3, scratch).

A top-10 search cannot answer "which classes are X for line Y": the answer is every row of a grid that meets a
condition, often dozens, or none. Here code filters the guides' own grid rows on keys in the shared vocabulary
only, and the answerer reads the list:

  keys     read from the question by a model (prompt file question_keys.txt): does it ask for a list, which carrier
           (from the pool's own carrier fields), which line codes (vocab.LINES), which appetite levels (vocab.SCALE),
           and which of a carrier's own printed levels (the legend meanings its marks carry, as the reader read them;
           shown to the model at run time, never typed into the prompt file). No word list: the model decides, the
           code only checks the keys are in the vocabulary or in that carrier's own levels.
  filter   every table row with placed marks (the document's own legend, as assembled) whose carrier is one named
           and that has a mark on a named line at a named level (for a carrier given its own printed levels, the
           mark's meaning must be one of them; two printed levels on one scale value stay apart). Nothing narrows by topic ("restaurant",
           "contractor"): the answerer decides which listed rows fit.
  passage  one extra passage, put before the search's 10: the keys, the count, and one line per row (carrier,
           page, section, row label, the column and the guide's own meaning). Over CAP rows, the CAP nearest the
           question by the same embeddings are listed and the rest counted.

  no list when the model does not call it a list question, when it gives neither a line nor a level, when every
  carrier it names has no marked grid in the pool, or when those grids have no column for any line it names
  (lists printed as text, and notes such as an asterisk, are left to the search).

  sections the segment key (owner, 2026-12-22): each carrier's printed sections (the section paths of its marked
           rows, as assembled; carriers with two or more) are shown to the model at run time like own levels; a
           carrier given sections keeps only its rows under them.

usage: ../.venv/bin/python dyn_list.py keys [listset|segset|unseenset]   reads every question's keys (3 asks, Haiku 5.5, 2-of-3
       per key); replies cached in runs_<tag>/question_keys[_listset|_segset].jsonl with the prompt version.
       ../.venv/bin/python dyn_list.py pick [261|listset|segset|unseenset] [dry]   row pick (owner, 2026-12-23): every row of each
       list read in batches of 40 (prompt row_pick.txt, Haiku 5.5, 3 asks, a row kept on 2 of 3); cached in
       runs_<tag>/row_pick[_listset|_segset].jsonl. Answers: dyn_eval.py answer_list, answer_seg, answer_pick
       Default list passage since 2026-12-23 (owner, "continue"): pick_passage(..., first=True) from today's picks (rows
       judged to fit first, then the other matched rows); read the picks again whenever a list's rows change.
"""

import asyncio
import json
import sys
from collections import Counter

import httpx
import numpy as np

import prompts as P
from paths import HERE, RUNS
from vocab import LINES, SCALE

sys.path.insert(0, str(HERE.parent))
from reader import call  # noqa: E402

CAP = 120
MODEL = "pilot-haiku-5-5"
ASKS = 3
AGREE = 2


def grid_rows(docs: dict) -> list[dict]:
    """Every table row that has at least one mark placed on the scale, from the assembled guides."""
    out = []
    for g, d in docs.items():
        for c in d["chunks"]:
            if c["kind"] == "table_row" and any(m["scale"] in SCALE for m in c.get("marks", [])):
                out.append({"guide": g, "carrier": d["carrier"], "page": c["page"], "ref": c["ref"],
                            "section": " › ".join(c.get("section_path") or []), "label": c.get("row_label") or "",
                            "marks": c["marks"], "text": c["text"]})
    return out


LEVELS = ("writes", "refers", "does_not_write")


def own_levels(rows: list[dict]) -> dict[str, list[tuple[str, str]]]:
    """Each carrier's own printed levels on its marked grids: the legend meanings its marks carry, with the scale value
    each was placed on. Both are the reader's readings of that document; nothing is typed in here (owner, 2026-12-22:
    keep the guide's own level label on each mark)."""
    seen: dict[str, set] = {}
    for r in rows:
        for m in r["marks"]:
            if m["scale"] in LEVELS and (m.get("meaning") or "").strip():
                seen.setdefault(r["carrier"], set()).add((m["meaning"].strip(), m["scale"]))
    return {c: sorted(v, key=lambda x: (LEVELS.index(x[1]), x[0])) for c, v in sorted(seen.items())}


def own_lines(own: dict[str, list[tuple[str, str]]]) -> str:
    """The own_levels slot: one line per carrier, its printed levels with the scale value each was read as."""
    return "\n  ".join(f"{c}: " + " | ".join(f'"{m}" ({s})' for m, s in v) for c, v in own.items()) or "(none)"


def own_map(keys: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for o in keys.get("own_levels") or []:
        out.setdefault(o["carrier"], set()).add(o["level"])
    return out


def own_sections(rows: list[dict]) -> dict[str, list[str]]:
    """Each carrier's printed sections on its marked grids: the section paths its marked rows sit under, as the reader's
    outputs were assembled; a carrier whose marked rows all sit under one section is left out (nothing to choose).
    Nothing is typed in here (owner, 2026-12-22: segment key)."""
    seen: dict[str, set] = {}
    for r in rows:
        if r["section"].strip():
            seen.setdefault(r["carrier"], set()).add(r["section"])
    return {c: sorted(v) for c, v in sorted(seen.items()) if len(v) >= 2}


def section_lines(secs: dict[str, list[str]]) -> str:
    """The sections slot: one line per carrier, its printed sections."""
    return "\n  ".join(f"{c}: " + " | ".join(f'"{s}"' for s in v) for c, v in secs.items()) or "(none)"


def sec_map(keys: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for o in keys.get("sections") or []:
        out.setdefault(o["carrier"], set()).add(o["section"])
    return out


def clean_keys(raw: dict, carriers: list[str], own: dict | None = None, secs: dict | None = None) -> dict:
    """Keep only keys in the vocabulary (and carriers in the pool, and printed levels and sections the named carrier's
    own grid carries); the model's other words are dropped."""
    mine = {(c, m) for c, v in (own or {}).items() for m, _ in v}
    mine_s = {(c, s) for c, v in (secs or {}).items() for s in v}
    ol = [o for o in raw.get("own_levels") or [] if isinstance(o, dict)]
    sl = [o for o in raw.get("sections") or [] if isinstance(o, dict)]
    return {"list": bool(raw.get("asks_for_list")),
            "carriers": [c for c in raw.get("carriers") or [] if c in carriers],
            "lines": [l for l in raw.get("lines") or [] if l in LINES],
            "levels": [s for s in raw.get("levels") or [] if s in SCALE and s not in ("not_stated", "not_appetite")],
            "own_levels": [{"carrier": o.get("carrier"), "level": o.get("level")} for o in ol
                           if (o.get("carrier"), o.get("level")) in mine],
            "sections": [{"carrier": o.get("carrier"), "section": o.get("section")} for o in sl
                         if (o.get("carrier"), o.get("section")) in mine_s]}


def filtered(rows: list[dict], keys: dict) -> list[tuple[dict, list[dict]]] | None:
    """Rows of a named carrier (any, when none is named) with a mark on a named line (any, when none) at a named
    level: for a carrier the keys give its own printed levels for, a mark whose meaning is one of them; for any other,
    a mark whose scale value is named. A carrier the keys give sections for keeps only its rows under them (segment
    key). None = no list: not a list question, neither a line, a level nor a section, or no named carrier has a marked
    grid."""
    own, sec = own_map(keys), sec_map(keys)
    if not keys["list"] or not (keys["lines"] or keys["levels"] or own or sec):
        return None
    if keys["carriers"] and not any(r["carrier"] in keys["carriers"] for r in rows):
        return None
    mine = [r for r in rows if not keys["carriers"] or r["carrier"] in keys["carriers"]]
    if keys["lines"] and not any(set(m.get("lines") or []) & set(keys["lines"]) for r in mine for m in r["marks"]):
        return None  # no-column rule (owner, 2026-12-22): these grids have no column for the line, so they cannot speak to it
    out = []
    for r in rows:
        if keys["carriers"] and r["carrier"] not in keys["carriers"]:
            continue
        if r["carrier"] in sec and r["section"] not in sec[r["carrier"]]:
            continue  # segment key (owner, 2026-12-22): a carrier given sections keeps only its rows under them
        hit = [m for m in r["marks"]
               if (not keys["lines"] or set(m.get("lines") or []) & set(keys["lines"]))
               and ((m.get("meaning") or "").strip() in own[r["carrier"]] if r["carrier"] in own
                    else (not keys["levels"] or m["scale"] in keys["levels"]))]
        if hit:
            out.append((r, hit))
    return out


def describe(keys: dict) -> str:
    """What the list holds, as its passage's first sentence says it: carrier(s) (with sections when given), line(s)
    and level(s)."""
    own = own_map(keys)
    rest = ' or '.join(keys['levels']) or 'at any level'
    if own:  # the guide's own printed level, as the reader read it
        parts = "; ".join(f"{c} " + " or ".join(f'"{l}"' for l in sorted(ls)) for c, ls in own.items())
        named = keys["carriers"] and all(c in own for c in keys["carriers"])
        level = f"{parts} (the guide's own level)" + ("" if named else f"; other carriers {rest}")
    else:
        level = rest
    who = ', '.join(keys['carriers']) or 'any carrier'
    sec = sec_map(keys)
    if sec:  # named only when given, so a list without sections reads as before
        who += " (" + "; ".join(f"{c}: only rows printed under " + " or ".join(f'"{s}"' for s in sorted(ss))
                                for c, ss in sorted(sec.items())) + ")"
    return f"rows of {who} with {' or '.join(keys['lines']) or 'any line'} marked {level}"


NAMED_NOTE = (" Each line: the row's name in quotes, its marks, then the carrier, page and the heading the row is"
              " printed under (the heading is not part of the name).")


def cells_of(hit: list[dict]) -> str:
    return "; ".join(f"{m['col'] or 'column'}: {m.get('meaning') or m['cell']}" for m in hit)


def row_line(r: dict, hit: list[dict], style: str = "named") -> str:
    if style == "path":
        return f"- {r['carrier']} p{r['page']}{' › ' + r['section'] if r['section'] else ''} › {r['label']} — {cells_of(hit)}"
    return (f"- \"{r['label']}\" — {cells_of(hit)} ({r['carrier']} p{r['page']}"
            + (f"; under heading: {r['section']}" if r['section'] else "") + ")")


def passage(found: list[tuple[dict, list[dict]]], keys: dict, rank: np.ndarray | None = None, style: str = "named") -> str:
    """The list as one passage. rank: the rows' order by closeness to the question (indices into found). style "named"
    (owner, 2026-12-22): each row's name in quotes first, then its marks, then carrier, page and the heading it is
    printed under, so a heading is not read as part of the name; "path": the earlier carrier › page › section › name."""
    head = f"Filtered list from the guides' grids: {describe(keys)}. {len(found)} row(s) match."
    if found and style == "named":
        head += NAMED_NOTE
    if not found:
        return head + " No marked grid row matches."  # hedge dropped (owner, 2026-12-22)
    order = list(rank) if rank is not None else list(range(len(found)))
    shown = order[:CAP]
    lines = [row_line(*found[i], style) for i in shown]
    more = f"\n({len(found) - len(shown)} more rows match and are not listed; these are the {len(shown)} closest to the question.)" \
        if len(found) > len(shown) else ""
    return head + "\n" + "\n".join(lines) + more


def pick_passage(found: list[tuple[dict, list[dict]]], keys: dict, rank: np.ndarray | None, picked: set[str],
                 first: bool = False) -> str:
    """Row pick (owner, 2026-12-23): the list passage from the rows a reader judged to fit the whole question (picked:
    their refs). first=False ("pick"): only those rows; first=True ("pickfirst"): those rows, then the other matched
    rows, CAP rows in all. Same first sentence and row lines as passage(); an empty list keeps passage()'s text."""
    if not found:
        return passage(found, keys, rank)
    order = list(rank) if rank is not None else list(range(len(found)))
    fit = [i for i in order if found[i][0]["ref"] in picked]
    head = (f"Filtered list from the guides' grids: {describe(keys)}. {len(found)} row(s) match. A reader went through"
            f" all {len(found)} and judged {len(fit)} of them to fit the whole question")
    if not first:
        if not fit:
            return head + "; none was judged to fit."
        shown = fit[:CAP]
        more = f"\n({len(fit) - len(shown)} more rows judged to fit are not listed; these are the {len(shown)} closest to the question.)" \
            if len(fit) > len(shown) else ""
        return head + "; only those are listed." + NAMED_NOTE + "\n" + "\n".join(row_line(*found[i]) for i in shown) + more
    shown = fit[:CAP]
    others = [i for i in order if i not in set(fit)][: CAP - len(shown)]
    text = head + "; they are listed first, then the other rows that match." + NAMED_NOTE
    text += "\nJudged to fit the question:" + ("\n" + "\n".join(row_line(*found[i]) for i in shown) if shown else " none.")
    if others:
        text += "\nOther rows that match the carrier, line and level, judged not to fit:\n" + "\n".join(row_line(*found[i]) for i in others)
    left = len(found) - len(shown) - len(others)
    if left:
        text += f"\n({left} more rows match and are not listed.)"
    return text


def keys_json(text: str) -> dict:
    s, e = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[s : e + 1]) if s >= 0 and e > s else {}
    except json.JSONDecodeError:
        return {}


def majority(asks: list[dict], carriers: list[str], own: dict | None = None, secs: dict | None = None) -> dict:
    """2 of 3 per key: a list question when two asks say so; a carrier, line, level, printed level or section when
    two asks give it."""
    got = [clean_keys(a, carriers, own, secs) for a in asks]
    out = {"list": sum(g["list"] for g in got) >= AGREE}
    for k in ("carriers", "lines", "levels"):
        n = Counter(v for g in got if g["list"] for v in set(g[k]))
        out[k] = sorted(v for v, c in n.items() if c >= AGREE)
    n = Counter(v for g in got if g["list"] for v in {(o["carrier"], o["level"]) for o in g["own_levels"]})
    out["own_levels"] = [{"carrier": c, "level": l} for (c, l), k in sorted(n.items()) if k >= AGREE]
    n = Counter(v for g in got if g["list"] for v in {(o["carrier"], o["section"]) for o in g["sections"]})
    out["sections"] = [{"carrier": c, "section": s} for (c, s), k in sorted(n.items()) if k >= AGREE]
    return out


async def read_keys(questions: list[dict], carriers: list[str], own: dict, name: str = "question_keys",
                    secs: dict | None = None) -> dict[str, dict]:
    """Every question's keys; cached replies are reused only when the prompt version is today's. The sections slot is
    filled only when the prompt has it (the prompt before the segment key has none)."""
    ver = P.version("question_keys")
    extra = {"sections": section_lines(secs or {})} if "sections" in P.slots("question_keys") else {}
    secs = secs if extra else None
    cache_f = RUNS / f"{name}.jsonl"
    cache = {}
    if cache_f.exists():
        cache = {r["qid"]: r for r in map(json.loads, cache_f.open()) if r["version"] == ver}
    sem = asyncio.Semaphore(8)

    async def one(client, q):
        if q["id"] in cache:
            return cache[q["id"]]
        prompt = P.fill("question_keys", carriers=json.dumps(carriers, ensure_ascii=False), lines=json.dumps(LINES),
                        own_levels=own_lines(own), question=q["question"], **extra)
        asks = []
        for _ in range(ASKS):
            async with sem:
                try:
                    r = await call(client, MODEL, [{"role": "user", "content": prompt}], 4000)
                    asks.append(keys_json(r["text"]))
                except Exception as e:  # a failed ask counts as no vote
                    asks.append({"error": str(e)[:200]})
        return {"qid": q["id"], "version": ver, "asks": asks, "keys": majority(asks, carriers, own, secs)}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(one(client, q) for q in questions))
    RUNS.mkdir(exist_ok=True)
    cache_f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    return {r["qid"]: r["keys"] for r in out}


PICK_BATCH = 40


def pick_rows_text(batch: list[tuple[dict, list[dict]]]) -> str:
    """The rows slot: one numbered line per row, its name, heading, marks, carrier and page."""
    return "\n".join(f"{n}. name: \"{r['label']}\" | heading: {r['section'] or '(none)'} | marks: {cells_of(hit)}"
                     f" | {r['carrier']} p{r['page']}" for n, (r, hit) in enumerate(batch, 1))


def pick_json(text: str, n: int) -> list[int] | None:
    """The row numbers a reply gives (1..n); None when the reply has no readable "fit" list (no vote)."""
    got = keys_json(text).get("fit")
    if not isinstance(got, list):
        return None
    out = set()
    for x in got:
        try:
            k = int(x)
        except (TypeError, ValueError):
            continue
        if 1 <= k <= n:
            out.add(k)
    return sorted(out)


async def read_picks(items: list[tuple[dict, list, dict]], name: str, dry: bool = False) -> dict[str, set[str]]:
    """Row pick (owner, 2026-12-23): for each (question, found, keys) with a non-empty list, every row in batches of
    PICK_BATCH in the list's own order, each batch asked ASKS times; a row is kept when AGREE asks give it. Cached in
    runs_<tag>/<name>.jsonl; a reply is reused only when the prompt version and the list's rows are today's. Returns
    qid -> the refs judged to fit. dry: count the calls to make, no call."""
    ver = P.version("row_pick")
    cache_f = RUNS / f"{name}.jsonl"
    cache = {}
    if cache_f.exists():
        cache = {r["qid"]: r for r in map(json.loads, cache_f.open()) if r["version"] == ver}
    todo = [(q, f, k) for q, f, k in items if f and not (q["id"] in cache and cache[q["id"]]["refs"] == [r["ref"] for r, _ in f])]
    calls = sum(ASKS * -(-len(f) // PICK_BATCH) for _, f, _ in todo)
    print(f"{name}: {len(items)} lists, {sum(bool(f) for _, f, _ in items)} not empty, {len(todo)} to read, {calls} calls")
    if dry:
        return {}
    sem = asyncio.Semaphore(10)

    async def ask(client, prompt, n):
        async with sem:
            try:
                r = await call(client, MODEL, [{"role": "user", "content": prompt}], 4000)
                got = pick_json(r["text"], n)
                return got if got is not None else {"error": "no fit list", "text": r["text"][:300]}
            except Exception as e:  # a failed ask counts as no vote
                return {"error": str(e)[:200]}

    async def one(client, q, found, keys):
        refs = [r["ref"] for r, _ in found]
        if q["id"] in cache and cache[q["id"]]["refs"] == refs:
            return cache[q["id"]]
        batches, picked = [], []
        parts = [found[s : s + PICK_BATCH] for s in range(0, len(found), PICK_BATCH)]
        prompts_ = [P.fill("row_pick", listed=describe(keys), question=q["question"], rows=pick_rows_text(b)) for b in parts]
        asks = await asyncio.gather(*(ask(client, pr, len(b)) for pr, b in zip(prompts_, parts) for _ in range(ASKS)))
        for bi, b in enumerate(parts):
            got = asks[bi * ASKS : (bi + 1) * ASKS]
            n = Counter(x for g in got if isinstance(g, list) for x in g)
            keep = sorted(x for x, c in n.items() if c >= AGREE)
            batches.append({"asks": got, "keep": keep})
            picked += [b[x - 1][0]["ref"] for x in keep]
        return {"qid": q["id"], "version": ver, "refs": refs, "batches": batches, "picked": picked}
    async with httpx.AsyncClient() as client:
        out = await asyncio.gather(*(one(client, q, f, k) for q, f, k in items if f))
    keep_old = {r["qid"]: r for r in cache.values() if r["qid"] not in {o["qid"] for o in out}}
    RUNS.mkdir(exist_ok=True)
    cache_f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in list(keep_old.values()) + out))
    bad = sum(isinstance(a, dict) for r in out for b in r["batches"] for a in b["asks"])
    print(f"{name}: failed asks (no vote) {bad}")
    return {r["qid"]: set(r["picked"]) for r in out}


def picks_of(name: str) -> dict[str, dict]:
    """The cached picks of today's prompt version, by question."""
    ver = P.version("row_pick")
    f = RUNS / f"{name}.jsonl"
    return {r["qid"]: r for r in map(json.loads, f.open()) if r["version"] == ver} if f.exists() else {}


PICK_SETS = {"261": (None, "question_keys", "row_pick"),  # test-only question sets: file under questions/, keys, picks
             "listset": ("list_questions.jsonl", "question_keys_listset", "row_pick_listset"),
             "segset": ("segment_questions.jsonl", "question_keys_segset", "row_pick_segset"),
             "unseenset": ("list_unseen.jsonl", "question_keys_unseenset", "row_pick_unseenset")}


if __name__ == "__main__" and sys.argv[1:2] == ["pick"]:
    from dyn_eval import PILOT, all_questions, docs
    d = docs(PILOT)
    gr = grid_rows(d)
    dry = "dry" in sys.argv[2:]
    for s in [a for a in sys.argv[2:] if a in PICK_SETS] or list(PICK_SETS):
        f, kname, pname = PICK_SETS[s]
        qs = all_questions() if f is None else [json.loads(l) for l in (HERE.parent / "questions" / f).open()]
        ks = {r["qid"]: r["keys"] for r in map(json.loads, (RUNS / f"{kname}.jsonl").open())}
        items = [(q, fo, ks[q["id"]]) for q in qs if (fo := filtered(gr, ks[q["id"]])) is not None]
        got = asyncio.run(read_picks(items, pname, dry))
        for q, fo, _ in items:
            if q["id"] in got:
                print(f"  {q['id']:34} rows {len(fo):4}  picked {len(got[q['id']]):4}")

if __name__ == "__main__" and sys.argv[1:2] == ["keys"]:
    from dyn_eval import PILOT, all_questions, docs
    d = docs(PILOT)
    gr = grid_rows(d)
    own, secs = own_levels(gr), own_sections(gr)
    cs = [d[g]["carrier"] for g in PILOT]
    sets = {"listset": ("list_questions.jsonl", "question_keys_listset"),  # test-only question sets
            "segset": ("segment_questions.jsonl", "question_keys_segset"),
            "unseenset": ("list_unseen.jsonl", "question_keys_unseenset")}
    if sys.argv[2:3] and sys.argv[2] in sets:
        f, cache = sets[sys.argv[2]]
        qs = [json.loads(l) for l in (HERE.parent / "questions" / f).open()]
        ks = asyncio.run(read_keys(qs, cs, own, cache, secs))
    else:
        ks = asyncio.run(read_keys(all_questions(), cs, own, secs=secs))
    lst = {q: k for q, k in ks.items() if k["list"]}
    print(f"{len(ks)} questions; read as list questions: {len(lst)}")
    for q, k in sorted(lst.items()):
        print(f"  {q:34} {k}")
