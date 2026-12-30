"""Insights pilot, step 3 (code only, no model): check every reading against the PDF text layer, nest
the blocks under the document's headings, apply the document's key to table marks, and write
  insights/<model>/<guide>.json  the insight document
  units/<model>.jsonl            one search unit per paragraph, list item, note and table row
  checks/<model>.json            verification and completeness per guide

usage: build.py MODEL[,MODEL]
"""

import json
import re
import sys
import unicodedata
from collections import Counter

import pypdfium2 as pdfium

from reader import GUIDES, ROOT, text_layer

TIER = {
    **dict.fromkeys(["eligibility", "ineligibility", "capacity_limits", "underwriting_conditions", "deductibles", "pricing", "binding_submission", "territory"], "core"),
    **dict.fromkeys(["coverage_features", "product_overview", "definitions_legend"], "supporting"),
}
MARK_WORDS = re.compile(r"\b(dot|circle|check|tick|icon|square|bullet|star|triangle|shaded|shading|mark|colou?r|green|amber|orange|red|yellow|blue|grey|gray)\b|[✓✔●•✕✗×■★▲]", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"-\s*\n\s*", "", s)  # a word hyphenated across a line break
    s = re.sub(r"[•●▪■◦○◆►✓✔●•]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9$%&']+(?:[.,/][a-z0-9]+)*", norm(s))


class Page:
    def __init__(self, text: str):
        self.flat = norm(text)
        self.toks = Counter(tokens(text))
        self.words = sum(self.toks.values())

    def check(self, s: str) -> str:
        """verified: found as written; close: >= 90% of its words are on the page (order differs, e.g.
        columns interleaved in the text layer); not_found; visual: nothing on the page to check against."""
        if self.words < 5:
            return "visual"
        n = norm(s)
        if not n:
            return "visual"
        if n in self.flat:
            return "verified"
        t = Counter(tokens(s))
        total = sum(t.values())
        if total == 0:
            return "visual"
        hit = sum(min(c, self.toks[w]) for w, c in t.items())
        return "close" if hit / total >= 0.9 else "not_found"


def is_mark(cell: str) -> bool:
    c = cell.strip()
    return bool(c) and (MARK_WORDS.search(c) is not None or all(not ch.isalnum() for ch in c))


SHAPES = {"check": "✓", "tick": "✓", "✔": "✓", "✓": "✓", "dot": "●", "circle": "●", "bullet": "●", "●": "●", "•": "●",
          "x": "✕", "cross": "✕", "✕": "✕", "✗": "✕", "×": "✕", "square": "■", "■": "■", "star": "★", "*": "*", "triangle": "▲"}
COLOURS = {"green": "green", "yellow": "yellow", "amber": "yellow", "orange": "orange", "red": "red", "blue": "blue", "grey": "grey", "gray": "grey"}


def features(s: str) -> tuple[set, set]:
    low = (s or "").lower()
    words = re.findall(r"[a-z]+|[^\sa-z0-9]", low)
    return {SHAPES[w] for w in words if w in SHAPES}, {COLOURS[w] for w in words if w in COLOURS}


def meaning(cell: str, legend: list[dict]) -> str | None:
    """The key's meaning for a mark cell, matched on shape and colour (a page may call the same mark
    "● dot", "dot (yellow)" or "yellow circle"). Colours must agree when both name one; a tie is no match."""
    for e in legend:  # a printed mark such as "NA" matches its key entry word for word
        m = norm(e.get("mark") or e.get("symbol") or "")
        if m and norm(cell) == m:
            return e.get("meaning")
    shape, colour = features(cell)
    scored = []
    for e in legend:
        es, ec = features(e.get("mark") or e.get("symbol") or "")
        if colour and ec and not (colour & ec):
            continue
        score = 2 * len(shape & es) + len(colour & ec)
        if score:
            scored.append((score, e.get("meaning")))
    scored.sort(key=lambda x: -x[0])
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0] and scored[0][1] != scored[1][1]):
        return None
    return scored[0][1]


def build(model: str) -> None:
    units, checks = [], {}
    for guide, meta in GUIDES.items():
        gdir = ROOT / f"runs/{model}/{guide}"
        docf = gdir / "document.json"
        if not docf.exists():
            continue
        doc_rec = json.loads(docf.read_text())
        drd = doc_rec.get("parsed") or {}
        profile = drd.get("profile") or {}
        heads = {h["ref"]: h for h in drd.get("headings", []) if isinstance(h, dict) and "ref" in h}
        doc_legend = [e for e in drd.get("legend", []) if isinstance(e, dict)]
        pdf = pdfium.PdfDocument(str(ROOT / f"pdfs/{guide}.pdf"))
        stack: list[tuple[int, str]] = []
        out_pages, c = [], Counter()
        covered_words = total_words = 0
        title = profile.get("title") or guide
        lines = [x.get("code") for x in profile.get("lines_of_business", []) if isinstance(x, dict)]
        for i in range(len(pdf)):
            f = gdir / f"p{i + 1:03d}.json"
            rec = json.loads(f.read_text()) if f.exists() else {"ok": False}
            page = Page(text_layer(pdf, i))
            if not rec.get("ok"):
                c["pages_unread"] += 1
                total_words += page.words
                continue
            p = rec["parsed"]
            # A page tab: a short running line that is not the title, the carrier, a number or a form code
            # (e.g. "Habitation" on a grid page). Tables take it as context; the heading path belongs to prose.
            tabs = []
            for r in map(str, p.get("running_text") or []):
                r = re.sub(re.escape(title), "", r, flags=re.I).strip(" -–|") if title.lower() in r.lower() else r
                if (re.search(r"[A-Za-z]", r) and not re.search(r"\d", r) and len(r.split()) <= 6 and norm(r) not in norm(title)
                        and norm(meta["carrier"]) not in norm(r) and "©" not in r):
                    tabs.append(r)
            running = Counter(t for r in p.get("running_text") or [] for t in tokens(str(r)))
            page_toks = page.toks - running
            got = Counter()
            for b in p.get("blocks", []):
                ref = f"p{i + 1}.{b.get('id')}"
                kind, topic = b.get("kind"), b.get("topic")
                b["ref"], b["tier"] = ref, TIER.get(topic, "background")
                if kind == "heading":
                    h = heads.get(ref, {})
                    if not h.get("ignore"):
                        lvl = int(h.get("level") or b.get("level") or 1)
                        stack = [s for s in stack if s[0] < lvl] + [(lvl, b.get("text", ""))]
                    b["check"] = page.check(b.get("text", ""))
                    c[f"block_{b['check']}"] += 1
                    if b["check"] in ("verified", "close"):
                        got += Counter(tokens(b.get("text", "")))
                    continue
                path = [s[1] for s in stack if norm(s[1]) != norm(title)]
                b["section_path"] = path
                head = f"{meta['carrier']} — {title}" + (f" › {' › '.join(path)}" if path else "")
                if kind == "table":
                    b["section_path"] = path = tabs
                    head = f"{meta['carrier']} — {title}" + (f" › {' › '.join(tabs)}" if tabs else "")
                    t = b.get("table") or {}
                    cols = t.get("columns") or []
                    legend = doc_legend + [{"mark": e.get("symbol"), "meaning": e.get("meaning")} for e in t.get("legend") or [] if isinstance(e, dict)]
                    group = None
                    for r_i, row in enumerate(t.get("rows", [])):
                        cells = [str(x) for x in row.get("cells", [])]
                        row["checks"] = []
                        for x in cells:
                            ck = "visual" if is_mark(x) else page.check(x) if x.strip() else "empty"
                            row["checks"].append(ck)
                            c[f"cell_{ck}"] += 1
                            if ck in ("verified", "close"):
                                got += Counter(tokens(x))
                        filled = [x for x in cells if x.strip()]
                        if len(filled) == 1 and cells and cells[0].strip():
                            group = cells[0]
                            continue
                        parts = []
                        for k, x in enumerate(cells):
                            if not x.strip():
                                continue
                            name = (cols[k] if k < len(cols) else "").strip()
                            mean = meaning(x, legend) if is_mark(x) or len(x) <= 4 else None
                            val = x + (f" ({mean})" if mean and norm(mean) not in norm(x) else "")
                            parts.append(f"{name}: {val}" if name else val)
                        ctx = head + (f" › {t.get('title')}" if t.get("title") and t.get("title") not in path else "") + (f" › {group}" if group else "")
                        units.append({"guide": guide, "page": i + 1, "ref": f"{guide}:{ref}.r{r_i + 1}", "kind": "table_row", "topic": topic,
                                      "tier": b["tier"], "lines": lines, "check": "visual" if any(ck == "visual" for ck in row["checks"]) else "text",
                                      "text": f"{ctx}\n" + " | ".join(parts)})
                else:
                    b["check"] = page.check(b.get("text", ""))
                    c[f"block_{b['check']}"] += 1
                    if b["check"] in ("verified", "close"):
                        got += Counter(tokens(b.get("text", "")))
                    units.append({"guide": guide, "page": i + 1, "ref": f"{guide}:{ref}", "kind": kind, "topic": topic, "tier": b["tier"],
                                  "lines": lines, "check": b["check"], "text": f"{head}\n{b.get('text', '')}"})
            for fct in p.get("facts", []):
                fct["check"] = page.check(fct.get("quote", ""))
                c[f"fact_{fct['check']}"] += 1
                c[f"facttype_{fct.get('type')}"] += 1
            pw = sum(page_toks.values())
            covered_words += sum(min(n, got[w]) for w, n in page_toks.items())
            total_words += pw
            out_pages.append({"page": i + 1, **p})
        c["completeness_pct"] = round(100 * covered_words / max(total_words, 1), 1)
        checks[guide] = dict(c)
        dest = ROOT / f"insights/{model}/{guide}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"guide": guide, "carrier": meta["carrier"], "model": model, "profile": profile,
                                    "legend": doc_legend, "pages": out_pages}, ensure_ascii=False, indent=1))
    (ROOT / "units").mkdir(exist_ok=True)
    (ROOT / f"units/{model}.jsonl").write_text("".join(json.dumps(u, ensure_ascii=False) + "\n" for u in units))
    (ROOT / "checks").mkdir(exist_ok=True)
    (ROOT / f"checks/{model}.json").write_text(json.dumps(checks, indent=1))
    print(model, "units", len(units))
    for g, cc in checks.items():
        print(f"  {g}: " + ", ".join(f"{k}={v}" for k, v in sorted(cc.items())))


if __name__ == "__main__":
    for m in sys.argv[1].split(","):
        build(m)
