"""Mark roles, step 1 (DYNAMIC_RULES.md, "Mark roles, step 1"): what every mark a document uses is for, decided from
the whole document (prompts/legend_roles.txt), asked 3 times (Haiku 5.5), settled 2 of 3. Step 1 was a survey only;
in step 2 (v12) `dyn_build.py` reads the settled roles (<out>/legend_roles_step1.json, written by `report`) to join a
cell's marks; v11 never reads them.

usage: dyn_marks.py roles GUIDE[,GUIDE]|all [dry] [--conc 4]
  dry: build every prompt, print its size and the cost estimate; no call.
"""

import argparse
import asyncio
import json
import re
import unicodedata
from collections import Counter, defaultdict

import httpx

import prompts as P
from dyn_build import legend_of, legend_pages, pages_of
from dyn_read import GUIDES, SYSTEM, ask, doc, img, survey_of, title_of, versions
from paths import OUT, RUNS
from vocab import LINES

ASKS, AGREE = 3, 2
IN_USD, OUT_USD, OUT_TOKENS = 0.10e-6, 0.50e-6, 3000  # Haiku 5.5 up to 100K prompt tokens; output guessed high


def cell_marks(guide: str) -> list[str]:
    """The marks the v11 page reads wrote in table cells: the part before ": " of each mark, distinct, as written."""
    f = OUT / f"{guide}.json"
    seen: list[str] = []
    if not f.exists():
        return seen
    for c in json.loads(f.read_text())["chunks"]:
        if c.get("kind") != "table_row":
            continue
        for m in c.get("marks", []):
            for part in (m.get("cell") or "").split(";"):
                k = part.split(":")[0].strip()
                if k and k not in seen:
                    seen.append(k)
    return seen[:60]


def build(guide: str) -> tuple[list[int], str] | None:
    entries = [e for e in survey_of(guide).get("legend") or [] if isinstance(e, dict)]
    texts = pages_of(guide)
    pages = legend_pages(guide, texts)
    if not entries or not pages:
        return None
    prompt = P.fill("legend_roles", title=title_of(guide), carrier=GUIDES[guide]["carrier"],
                    pages=", ".join(map(str, pages)),
                    entries="\n".join(f"- {e.get('mark')} = {e.get('meaning')} (page {e.get('page')})" for e in entries),
                    cell_marks="\n".join(f"- {m}" for m in cell_marks(guide)) or "none",
                    text="\n".join(f"[page {p}]\n{texts[p - 1]}" for p in pages),
                    document="\n".join(f"[page {i + 1}]\n{t}" for i, t in enumerate(texts)),
                    codes="|".join(LINES))
    return pages, prompt


async def roles(client, sem, guide: str, n: int) -> str:
    b = build(guide)
    if not b:
        return "none"
    pages, prompt = b
    d = doc(guide)
    content = [img(d, p - 1) for p in pages] + [{"type": "text", "text": prompt}]
    async with sem:
        return await ask(client, RUNS / guide / f"legend_roles.{n}.json",
                         [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         extra={"pages": pages, "ask": n, "prompts": versions("system", "legend_roles")})


def _flat(s) -> str:
    return re.sub(r"[^a-z0-9+*#†‡§✓✔×]", "", str(s or "").lower())


def _sym(s) -> str:
    """A printed symbol, colour or shape compared across asks: compatibility forms folded ("¹" -> "1"), case, spaces
    and joining punctuation ignored; every other symbol kept as printed ("●", "✕", "+", "*")."""
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    return "".join(ch for ch in s if not ch.isspace() and ch not in "-_/.,;:()[]{}'\"")


def keys_of(marks: list[dict]) -> list[str]:
    """Each mark of one ask, identified across asks (DYNAMIC_RULES.md, mark roles step 1 rule, as fixed for step 2):
    its symbol, with its colour too when this ask gives that symbol in more than one colour; with no symbol, its
    colour + shape; with neither, its printed meaning. Structure only: no symbol or word is typed in."""
    colours = defaultdict(set)
    for e in marks:
        if _sym(e.get("symbol")):
            colours[_sym(e.get("symbol"))].add(_sym(e.get("colour")))
    out = []
    for e in marks:
        s, c, sh = _sym(e.get("symbol")), _sym(e.get("colour")), _sym(e.get("shape"))
        if s:
            out.append(f"symbol:{s}|{c}" if len(colours[s]) > 1 else f"symbol:{s}")
        elif c or sh:
            out.append(f"look:{c}|{sh}")
        else:
            out.append("meaning:" + _flat(e.get("meaning")))
    return out


def sig(e: dict) -> tuple:
    role = e.get("role")
    return (role, tuple(sorted(e.get("adds") or [])) if role == "adds_line" else (),
            e.get("scale") if role == "level" else None)


def settle(guide: str) -> dict:
    """2 of 3 per mark: a mark's (role, adds, scale) given by at least 2 asks is settled, with the first agreeing
    ask's fields. A mark one ask lists twice (two meanings) counts once per ask for each; two settled readings of one
    mark (the document gives it two roles) are both kept. Readings fewer asks give are listed as unsettled."""
    asks = []
    for n in range(1, ASKS + 1):
        f = RUNS / guide / f"legend_roles.{n}.json"
        rec = json.loads(f.read_text()) if f.exists() else {}
        asks.append([e for e in (rec.get("parsed") or {}).get("marks") or [] if isinstance(e, dict)] if rec.get("ok") else None)
    keyed = [list(zip(keys_of(a), a)) if a is not None else None for a in asks]
    keys = []
    for a in keyed:
        for k, _ in a or []:
            if k not in keys:
                keys.append(k)
    settled, unsettled = [], []
    for k in keys:
        per_ask = [[e for kk, e in a if kk == k] if a is not None else [] for a in keyed]
        count, first = Counter(), {}
        for entries in per_ask:
            for s in dict.fromkeys(sig(e) for e in entries):
                count[s] += 1
                first.setdefault(s, next(e for e in entries if sig(e) == s))
        for s, n in count.items():
            if n >= AGREE:
                settled.append(first[s] | {"agree": n, "key": k})
            else:
                unsettled.append({"key": k, "reading": list(s), "asks": n, "mark": first[s].get("mark"),
                                  "meaning": first[s].get("meaning")})
    return {"asks_ok": sum(a is not None for a in asks), "settled": settled, "unsettled": unsettled}


def report(guides: list[str]) -> None:
    out = {}
    for g in guides:
        if not build(g):
            continue
        r = settle(g)
        out[g] = r
        v11 = {_flat(e.get("meaning")): e.get("scale") for e in legend_of(g)}
        print(f"\n== {g}: asks ok {r['asks_ok']}/3, settled {len(r['settled'])}, unsettled {len(r['unsettled'])}")
        for e in r["settled"]:
            if e.get("role") == "level":
                old = v11.get(_flat(e.get("meaning")))
                tag = "" if old == e.get("scale") else f"  [v11 scale {old}]"
                print(f"  level  {e.get('mark')!s:28.28} = {e.get('meaning')!s:45.45} {e.get('scale')}{tag}")
            else:
                print(f"  {e.get('role'):14} {e.get('mark')!s:28.28} = {e.get('meaning')!s:40.40} adds={e.get('adds')} "
                      f"cond={str(e.get('condition'))[:50]!r} scope={str(e.get('scope'))[:50]!r} ({e['agree']}/3)")
        for u in r["unsettled"]:
            print(f"  UNSETTLED {u['mark']!s:28.28} = {u.get('meaning')!s:40.40} reading={u['reading']} ({u['asks']}/3)")
    (OUT / "legend_roles_step1.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


def estimate(guides: list[str]) -> None:
    total = 0.0
    for g in guides:
        b = build(g)
        if not b:
            print(f"{g}: no key, not sent")
            continue
        pages, prompt = b
        rec = json.loads((RUNS / g / "legend.json").read_text())
        old_in = rec["attempts"][-1]["usage"]["prompt_tokens"]  # v11's call: same images + key text + a shorter prompt
        add = (len(prompt) - len(P.fill("legend", title="", carrier="", pages="", entries="", text=""))) / 3.5
        tokens = old_in + add
        cost = ASKS * (tokens * (IN_USD if tokens <= 100_000 else 5 * IN_USD) + OUT_TOKENS * OUT_USD)
        total += cost
        print(f"{g}: pages {pages}, prompt chars {len(prompt):,}, est. tokens in {tokens:,.0f}, est. ${cost:.4f} for {ASKS} asks")
    print(f"estimate for all: ${total:.4f}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["roles", "report"])
    ap.add_argument("guides")
    ap.add_argument("dry", nargs="?")
    ap.add_argument("--conc", type=int, default=4)
    a = ap.parse_args()
    guides = list(GUIDES) if a.guides == "all" else a.guides.split(",")
    if a.step == "report":
        report(guides)
        return
    if a.dry == "dry":
        estimate(guides)
        return
    sem = asyncio.Semaphore(a.conc)
    async with httpx.AsyncClient() as client:
        jobs = [(g, n, roles(client, sem, g, n)) for g in guides for n in range(1, ASKS + 1)]
        res = await asyncio.gather(*(j for _, _, j in jobs))
    for (g, n, _), r in zip(jobs, res):
        print(g, n, r)
    report(guides)


if __name__ == "__main__":
    asyncio.run(main())
