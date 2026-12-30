"""Dynamic reader, the model calls (DYNAMIC_RULES.md): survey (per document), legend (per document with a key:
the page(s) that print it), terr (per document with a document- or section-level territory claim), read and read2
(per page), settle (per page with leftovers, failed quotes or cells that disagree or cannot be placed).
Replies are cached under <runs>/<guide>/ and reused only when the prompt versions they record equal today's
files and the inputs they record (pages, claims, issues) are unchanged. Costs go to ../runs/spend.jsonl (the pilot's log).

usage: [DYN_TAG=v3] dyn_read.py survey|legend|terr|colines|seclines|read|reread|read2|settle GUIDE[,GUIDE|all] [--conc 4]
order: survey, legend, terr, read, reread, read2, colines, seclines, (dyn_build issues), settle
"""

import argparse
import asyncio
import hashlib
import json
import pathlib
import sys

import httpx
import pypdfium2 as pdfium

from paths import GUIDES_FILE, HERE, RUNS

sys.path.insert(0, str(HERE.parent))
from reader import call, parse_json, render, text_layer  # noqa: E402  (the pilot's helpers)

import prompts as P  # noqa: E402
from dyn_build import (first_read, legend_hint, legend_of, legend_pages, mark_headers, pages_of,  # noqa: E402
                       reread_needed, section_line_claims, check_claims, tables, CHECKS, check_file,
                       document_line_claims, doclines_file)
from vocab import LINES  # noqa: E402

MODEL = "pilot-haiku-5-5"
GUIDES = json.loads(GUIDES_FILE.read_text())

# Every prompt is a file in prompts/ (see prompts/README.md); code only fills it.
SYSTEM = P.load("system")
TERR_MODEL = "pilot-sonnet-5-5"  # the territory check's model (v9; v5-v8m: Haiku 5.5)
VERB = {"applies": "applies in", "excluded": "does not apply in", "limited": "is limited in"}


def doc(guide: str) -> pdfium.PdfDocument:
    return pdfium.PdfDocument(str(HERE / f"pdfs/{guide}.pdf"))


def img(d, i: int) -> dict:
    return {"type": "image_url", "image_url": {"url": render(d, i, 1600)}}


def versions(*names: str) -> list[str]:
    return [P.version(n) for n in names]


async def ask(client, dest: pathlib.Path, messages: list, max_tokens: int = 32000, extra: dict | None = None,
              temperature: float | None = None, model: str | None = None) -> str:
    """temperature: None sends none (the provider's default); a set temperature is recorded and is part of the cache."""
    extra = json.loads(json.dumps((extra or {}) | ({"temperature": temperature} if temperature is not None else {})
                                  | ({"model": model} if model else {})))  # as stored; a set model is part of the cache
    model = model or MODEL
    sent = "\n".join(p["text"] if isinstance(p, dict) and p.get("type") == "text" else p if isinstance(p, str) else ""
                     for m in messages for p in (m["content"] if isinstance(m["content"], list) else [m["content"]]))
    sent_hash = hashlib.sha256(sent.encode("utf-8")).hexdigest()[:16]
    if dest.exists():
        old = json.loads(dest.read_text())
        same_text = old.get("input") in (None, sent_hash)  # replies before v3 carry no hash: prompts and inputs decide
        if old.get("ok") and same_text and all(old.get(k) == v for k, v in extra.items()):
            return "cached"  # same prompt versions, the same inputs (pages, claims, issues) and the same text sent
    extra["input"] = sent_hash
    dest.parent.mkdir(parents=True, exist_ok=True)
    rec = {"model": model, "attempts": [], **extra}
    for _ in range(3):
        try:
            out = await call(client, model, messages, max_tokens, temperature=temperature)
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


def title_of(guide: str) -> str:
    return ((survey_of(guide).get("title") or {}).get("value")) or guide


async def survey(client, sem, guide: str) -> str:
    d = doc(guide)
    text = "\n".join(f"[page {i + 1}]\n{text_layer(d, i)}" for i in range(len(d)))
    prompt = P.fill("survey", pages=len(d), carrier=GUIDES[guide]["carrier"], text=text, lines="|".join(LINES))
    content = [img(d, i) for i in range(min(2, len(d)))] + [{"type": "text", "text": prompt}]
    async with sem:
        return await ask(client, RUNS / guide / "survey.json", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         extra={"prompts": versions("system", "survey")})


async def legend(client, sem, guide: str) -> str:
    """The key read from the page(s) that print it, with each mark's colour and shape, placed on the scale."""
    entries = [e for e in survey_of(guide).get("legend") or [] if isinstance(e, dict)]
    if not entries:
        return "none"
    d, texts = doc(guide), pages_of(guide)
    pages = legend_pages(guide, texts)
    if not pages:
        return "none"
    prompt = P.fill("legend", title=title_of(guide), carrier=GUIDES[guide]["carrier"], pages=", ".join(map(str, pages)),
                    entries="\n".join(f"- {e.get('mark')} = {e.get('meaning')} (page {e.get('page')})" for e in entries),
                    text="\n".join(f"[page {p}]\n{texts[p - 1]}" for p in pages))
    content = [img(d, p - 1) for p in pages] + [{"type": "text", "text": prompt}]
    async with sem:
        return await ask(client, RUNS / guide / "legend.json", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         extra={"pages": pages, "prompts": versions("system", "legend")})


async def terr(client, sem, guide: str) -> str:
    """Every survey territory claim (v8) and every passage or fact tag not judged already (v10), read again where it
    stands; the check says what it covers, its effect and whether its code is right."""
    texts = pages_of(guide)
    sent, *_ = check_claims(guide, survey_of(guide), texts)
    if not sent:
        return "none"
    lines = []
    for c in sent:
        where = ("the whole document" if c["level"] == "document" else f'the whole section "{c["heading"]}"'
                 if c["level"] == "section" else f'the passage "{c["text"]}"' if c["level"] == "passage"
                 else f'the part "{c["part"]}"')
        lines.append(f'{c["id"]}: claimed that {where} {VERB[c["effect"]]} {c["code"]} (page {c["page"]}): "{c["quote"]}"')
    pages = sorted({c["page"] for c in sent})[:6]
    prompt = P.fill("territory_check", title=title_of(guide), carrier=GUIDES[guide]["carrier"], claims="\n".join(lines),
                    pages="\n".join(f"[page {p}]\n{texts[p - 1]}" for p in pages))
    d = doc(guide)
    content = [img(d, p - 1) for p in pages] + [{"type": "text", "text": prompt}]
    async with sem:
        got = [await ask(client, RUNS / guide / check_file(n), [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         max_tokens=16000, extra={"claims": sent, "pages": pages, "prompts": versions("system", "territory_check")},
                         model=TERR_MODEL)
               for n in range(1, CHECKS + 1)]  # three separate asks, majority in dyn_build (v8m); Sonnet 5.5 (v9)
        return "FAILED" if "FAILED" in got else got[0]
    # temperature is not set: Haiku 5.5 refuses any non-default temperature (DYNAMIC_RULES.md, version 6 correction)


async def colines(client, sem, guide: str) -> str:
    """Which line of business each mark-column header is (version 3, item 2a)."""
    heads = mark_headers(guide)
    if not heads:
        return "none"
    s = survey_of(guide)
    lines = ", ".join(f"{x.get('printed')} ({x.get('code')})" for x in s.get("lines") or [] if isinstance(x, dict)) or "none found"
    prompt = P.fill("column_lines", title=title_of(guide), carrier=GUIDES[guide]["carrier"], lines=lines, codes="|".join(LINES),
                    columns="\n".join(f'- "{h}" (a row of its table: "{lab[:80]}")' for h, lab in heads))
    async with sem:
        return await ask(client, RUNS / guide / "column_lines.json", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                         max_tokens=4000, extra={"headers": [h for h, _ in heads], "prompts": versions("system", "column_lines")})


async def seclines(client, sem, guide: str) -> str:
    """Every section-level line claim, read again where it stands (version 3, item 2b)."""
    texts = pages_of(guide)
    claims = section_line_claims(survey_of(guide), texts)
    if not claims:
        return "none"
    pages = sorted({c["page"] for c in claims})[:4]
    shown = [c for c in claims]
    prompt = P.fill("section_lines_check", title=title_of(guide), carrier=GUIDES[guide]["carrier"],
                    claims="\n".join(f'{c["id"]}: the whole section "{c["heading"]}" (page {c["page"]}) is about {c["code"]}: "{c["quote"]}"' for c in shown),
                    pages="\n".join(f"[page {p}]\n{texts[p - 1]}" for p in sorted({c["page"] for c in claims})))
    d = doc(guide)
    content = [img(d, p - 1) for p in pages] + [{"type": "text", "text": prompt}]
    async with sem:
        return await ask(client, RUNS / guide / "section_lines.json", [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         max_tokens=8000, extra={"claims": claims, "prompts": versions("system", "section_lines_check")})


async def doclines(client, sem, guide: str) -> str:
    """Does each line the document names cover the whole document (IAT faults, fault 1)? Asked 3 times; 2 of 3 in
    dyn_build."""
    texts = pages_of(guide)
    s = survey_of(guide)
    claims = document_line_claims(s, texts)
    if not claims:
        return "none"
    pages = sorted({c["page"] for c in claims if c.get("page")} | {1})[:4]
    heads = [str(x["heading"]) for x in s.get("sections") or [] if isinstance(x, dict) and x.get("heading")][:60]
    prompt = P.fill("document_lines_check", title=title_of(guide), carrier=GUIDES[guide]["carrier"],
                    claims="\n".join(f'{c["id"]}: {c["code"]} (printed "{c["printed"]}", page {c["page"]}): "{c["quote"]}"' for c in claims),
                    sections="\n".join(f"- {h}" for h in heads) or "none found",
                    pages="\n".join(f"[page {p}]\n{texts[p - 1]}" for p in pages))
    d = doc(guide)
    content = [img(d, p - 1) for p in pages] + [{"type": "text", "text": prompt}]
    async with sem:
        got = [await ask(client, RUNS / guide / doclines_file(n), [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                         max_tokens=8000, extra={"claims": claims, "pages": pages, "prompts": versions("system", "document_lines_check")})
               for n in range(1, CHECKS + 1)]  # three separate asks, Haiku 5.5, no temperature
        return "FAILED" if "FAILED" in got else got[0]


def page_prompt(guide: str, d, i: int) -> str:
    s = survey_of(guide)
    lines = ", ".join(f"{x.get('printed')} ({x.get('code')})" for x in s.get("lines") or [] if isinstance(x, dict)) or "none found"
    params = "; ".join(str(x.get("name")) for x in s.get("parameters") or [] if isinstance(x, dict)) or "none found"
    return P.fill("page_read", page=i + 1, pages=len(d), title=title_of(guide), carrier=GUIDES[guide]["carrier"], lines=lines,
                  legend=legend_hint(legend_of(guide)), params=params, text=text_layer(d, i), codes="|".join(LINES))


async def read(client, sem, guide: str, d, i: int, second: bool = False) -> str:
    name = f"p{i + 1:03d}.read2.json" if second else f"p{i + 1:03d}.json"
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [img(d, i), {"type": "text", "text": page_prompt(guide, d, i)}]}]
    async with sem:
        return await ask(client, RUNS / guide / name, msgs, extra={"page": i + 1, "prompts": versions("system", "page_read")})


async def reread(client, sem, guide: str, d, i: int, missed: list[str]) -> str:
    """The page read again, with what the first reading missed (version 3, item 1)."""
    base = page_prompt(guide, d, i)  # same slots as page_read, plus what was missed
    s = survey_of(guide)
    prompt = P.fill("page_reread", page=i + 1, pages=len(d), title=title_of(guide), carrier=GUIDES[guide]["carrier"],
                    lines=", ".join(f"{x.get('printed')} ({x.get('code')})" for x in s.get("lines") or [] if isinstance(x, dict)) or "none found",
                    legend=legend_hint(legend_of(guide)), params="; ".join(str(x.get("name")) for x in s.get("parameters") or [] if isinstance(x, dict)) or "none found",
                    text=text_layer(d, i), codes="|".join(LINES), missed="\n".join(f"- {m}" for m in missed))
    assert prompt.startswith(base)  # the re-read is the page prompt word for word, then the note
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [img(d, i), {"type": "text", "text": prompt}]}]
    async with sem:
        return await ask(client, RUNS / guide / f"p{i + 1:03d}.reread.json", msgs,
                         extra={"page": i + 1, "missed": missed, "prompts": versions("system", "page_reread")})


def has_marks(guide: str, i: int) -> bool:
    p, _ = first_read(guide, i)
    return bool(tables(p))


async def settle(client, sem, guide: str, d, i: int, issues: dict) -> str:
    prompt = P.fill("settle",
        page=i + 1, pages=len(d), title=title_of(guide), carrier=GUIDES[guide]["carrier"], text=text_layer(d, i),
        legend=legend_hint(legend_of(guide)),
        leftover="\n".join(issues.get("leftover") or []) or "(none)",
        failed="\n".join(f"{k}: {v}" for k, v in issues.get("failed") or []) or "(none)",
        disagree="\n".join(f"{t}, row {r}, col {c}: {a} | {b}" for t, r, c, a, b in issues.get("disagree") or []) or "(none)")
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [img(d, i), {"type": "text", "text": prompt}]}]
    async with sem:
        return await ask(client, RUNS / guide / f"p{i + 1:03d}.settle.json", msgs,
                         extra={"page": i + 1, "issues": issues, "prompts": versions("system", "settle")})


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["survey", "legend", "terr", "colines", "seclines", "doclines", "read", "reread", "read2", "settle"])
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
            elif a.step == "legend":
                jobs.append((g, "doc", legend(client, sem, g)))
            elif a.step == "terr":
                jobs.append((g, "doc", terr(client, sem, g)))
            elif a.step == "colines":
                jobs.append((g, "doc", colines(client, sem, g)))
            elif a.step == "seclines":
                jobs.append((g, "doc", seclines(client, sem, g)))
            elif a.step == "doclines":
                jobs.append((g, "doc", doclines(client, sem, g)))
            elif a.step == "reread":
                jobs += [(g, p, reread(client, sem, g, d, p - 1, missed)) for p, missed in reread_needed(g).items()]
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
