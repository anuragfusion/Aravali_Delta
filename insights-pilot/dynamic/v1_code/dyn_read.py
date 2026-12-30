"""Dynamic reader, the model calls (DYNAMIC_RULES.md): survey (per document), read and read2 (per page),
settle (per page with leftovers, failed quotes or disagreements). Replies are cached under
runs/<guide>/; a rerun only calls what is missing. Costs go to ../runs/spend.jsonl (the pilot's log).

usage: dyn_read.py survey|read|read2|settle GUIDE[,GUIDE|all] [--conc 4]
"""

import argparse
import asyncio
import json
import pathlib
import sys

import httpx
import pypdfium2 as pdfium

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from reader import call, parse_json, render, text_layer  # noqa: E402  (the pilot's helpers)

import prompts as P  # noqa: E402
from vocab import LINES  # noqa: E402

MODEL = "pilot-haiku-5-5"
GUIDES = json.loads((HERE / "guides.json").read_text())
RUNS = HERE / "runs"

# Every prompt is a file in prompts/ (see prompts/README.md); code only fills it.
SYSTEM = P.load("system")


def doc(guide: str) -> pdfium.PdfDocument:
    return pdfium.PdfDocument(str(HERE / f"pdfs/{guide}.pdf"))


def img(d, i: int) -> dict:
    return {"type": "image_url", "image_url": {"url": render(d, i, 1600)}}


async def ask(client, dest: pathlib.Path, messages: list, max_tokens: int = 32000, extra: dict | None = None) -> str:
    if dest.exists() and json.loads(dest.read_text()).get("ok"):
        return "cached"
    dest.parent.mkdir(parents=True, exist_ok=True)
    rec = {"model": MODEL, "attempts": [], **(extra or {})}
    for _ in range(3):
        try:
            out = await call(client, MODEL, messages, max_tokens)
            rec["attempts"].append({k: out[k] for k in ("finish", "usage", "cost", "secs")})
            rec["raw"] = out["text"]
            rec["parsed"] = parse_json(out["text"])
            rec["ok"] = True
            break
        except Exception as e:  # off-schema or gateway error: try again, keep the reason
            rec["attempts"].append({"error": str(e)[:300]})
            rec["ok"] = False
    dest.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    return "ok" if rec["ok"] else "FAILED"


def survey_of(guide: str) -> dict:
    f = RUNS / guide / "survey.json"
    return json.loads(f.read_text()).get("parsed") or {} if f.exists() else {}


async def survey(client, sem, guide: str) -> str:
    d = doc(guide)
    text = "\n".join(f"[page {i + 1}]\n{text_layer(d, i)}" for i in range(len(d)))
    prompt = P.fill("survey", pages=len(d), carrier=GUIDES[guide]["carrier"], text=text, lines="|".join(LINES))
    content = [img(d, i) for i in range(min(2, len(d)))] + [{"type": "text", "text": prompt}]
    async with sem:
        return await ask(client, RUNS / guide / "survey.json", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         extra={"prompts": [P.version("system"), P.version("survey")]})


def page_prompt(guide: str, d, i: int) -> str:
    s = survey_of(guide)
    title = ((s.get("title") or {}).get("value")) or guide
    lines = ", ".join(f"{x.get('printed')} ({x.get('code')})" for x in s.get("lines") or [] if isinstance(x, dict)) or "none found"
    legend = "; ".join(f"{x.get('mark')} = {x.get('meaning')}" for x in s.get("legend") or [] if isinstance(x, dict)) or "none found"
    params = "; ".join(str(x.get("name")) for x in s.get("parameters") or [] if isinstance(x, dict)) or "none found"
    return P.fill("page_read", page=i + 1, pages=len(d), title=title, carrier=GUIDES[guide]["carrier"], lines=lines,
                              legend=legend, params=params, text=text_layer(d, i), codes="|".join(LINES))


async def read(client, sem, guide: str, d, i: int, second: bool = False) -> str:
    name = f"p{i + 1:03d}.read2.json" if second else f"p{i + 1:03d}.json"
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [img(d, i), {"type": "text", "text": page_prompt(guide, d, i)}]}]
    async with sem:
        return await ask(client, RUNS / guide / name, msgs, extra={"page": i + 1, "prompts": [P.version("system"), P.version("page_read")]})


def has_marks(guide: str, i: int) -> bool:
    f = RUNS / guide / f"p{i + 1:03d}.json"
    if not f.exists():
        return False
    p = json.loads(f.read_text()).get("parsed") or {}
    return any(b.get("kind") == "table" and b.get("has_marks") for b in p.get("blocks", []) if isinstance(b, dict))


async def settle(client, sem, guide: str, d, i: int, issues: dict) -> str:
    s = survey_of(guide)
    title = ((s.get("title") or {}).get("value")) or guide
    prompt = P.fill("settle", 
        page=i + 1, pages=len(d), title=title, carrier=GUIDES[guide]["carrier"], text=text_layer(d, i),
        leftover="\n".join(issues.get("leftover") or []) or "(none)",
        failed="\n".join(f"{k}: {v}" for k, v in issues.get("failed") or []) or "(none)",
        disagree="\n".join(f"{t}, row {r}, col {c}: {a} | {b}" for t, r, c, a, b in issues.get("disagree") or []) or "(none)")
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [img(d, i), {"type": "text", "text": prompt}]}]
    async with sem:
        return await ask(client, RUNS / guide / f"p{i + 1:03d}.settle.json", msgs, extra={"page": i + 1, "issues": issues, "prompts": [P.version("system"), P.version("settle")]})


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["survey", "read", "read2", "settle"])
    ap.add_argument("guides")
    ap.add_argument("--conc", type=int, default=4)
    a = ap.parse_args()
    guides = list(GUIDES) if a.guides == "all" else a.guides.split(",")
    sem = asyncio.Semaphore(a.conc)
    async with httpx.AsyncClient() as client:
        jobs = []
        for g in guides:
            d = doc(g)
            if a.step == "survey":
                jobs.append((g, "doc", survey(client, sem, g)))
            elif a.step == "read":
                jobs += [(g, i + 1, read(client, sem, g, d, i)) for i in range(len(d))]
            elif a.step == "read2":
                jobs += [(g, i + 1, read(client, sem, g, d, i, second=True)) for i in range(len(d)) if has_marks(g, i)]
            else:
                f = RUNS / g / "issues.json"
                issues = json.loads(f.read_text()) if f.exists() else {}
                jobs += [(g, int(p), settle(client, sem, g, d, int(p) - 1, iss)) for p, iss in issues.items()]
        res = await asyncio.gather(*(j[2] for j in jobs))
    done = {}
    for (g, p, _), r in zip(jobs, res):
        done[r] = done.get(r, 0) + 1
        if r == "FAILED":
            print(f"FAILED {a.step} {g} {p}")
    print(a.step, done)


if __name__ == "__main__":
    asyncio.run(main())
