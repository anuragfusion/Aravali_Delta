"""Dynamic reader, the code side (DYNAMIC_RULES.md). No model call here.

  issues    check every page's first read (and read2) against the text layer; write <runs>/<g>/issues.json
            (the pages the settle call must see: leftover text, quotes not found, cells that disagree or cannot be placed)
  assemble  merge settle replies, check everything again, and write <out>/<g>.json: the document profile,
            sections, legend, chunks with inherited scope, parameter cards and row cards
  gate      the pass marks G1-G5 and the reported numbers (G6, the answer test, is in dyn_eval.py)

usage: [DYN_TAG=v2] dyn_build.py issues|assemble|gate [GUIDE,...|all]
"""

import json
import os
import re
import subprocess
import sys
from collections import Counter

import pypdfium2 as pdfium

from paths import GUIDES_FILE, HERE, OUT, RUNS, TAG

sys.path.insert(0, str(HERE.parent))
from build import Page, norm, tokens  # noqa: E402  (the pilot's checks: verified / close / not_found / visual)
from reader import text_layer  # noqa: E402

from vocab import ALL_US, SCALE, SOME_US, state_named, valid_line, valid_state  # noqa: E402

GUIDES = json.loads(GUIDES_FILE.read_text())
OK = ("verified", "close")
EFFECTS = ("applies", "excluded", "limited")
SCOPE_KEYS = {"states": "applies", "excluded": "excluded", "limited": "limited"}
MARK_ROLES = TAG in ("v12", "v14", "v15") or os.environ.get("DYN_MARK_ROLES") == "1"  # mark roles, step 2 (DYNAMIC_RULES.md); off = v11
FIXES13 = TAG in ("v13", "v14", "v15") or os.environ.get("DYN_FIXES13") == "1"  # reading faults batch, items 2-3 (DYNAMIC_RULES.md); off = v11
DOC_LINES = TAG == "v15" or os.environ.get("DYN_DOC_LINES") == "1"  # document-lines check (DYNAMIC_RULES "IAT faults, fault 1"); off = v14


def rec(path) -> dict:
    if not path.exists():
        return {}
    r = json.loads(path.read_text())
    return r.get("parsed") or {} if r.get("ok") else {}


def pages_of(guide: str) -> list[str]:
    d = pdfium.PdfDocument(str(HERE / f"pdfs/{guide}.pdf"))
    return [text_layer(d, i) for i in range(len(d))]


def words(s: str) -> list[str]:
    """Tokens counted as words for coverage. One-letter tokens are left out: some text layers write a bullet as a
    letter (Arch "n", AXIS "x"), which is not a printed word (DYNAMIC_RULES.md, version 2, item 5)."""
    return [w for w in tokens(s) if not (len(w) == 1 and w.isalpha())]


# ---------- the document's own legend, used to place a mark cell on the shared scale ----------
def legend_of(guide: str) -> list[dict]:
    """The legend call's reading (marks with colour and shape, each placed on the scale); else the survey's list,
    which has no placement, so nothing is placed from it."""
    lg = rec(RUNS / guide / "legend.json").get("legend")
    src = lg if lg else rec(RUNS / guide / "survey.json").get("legend")
    return [e for e in src or [] if isinstance(e, dict)]


def legend_hint(legend: list[dict]) -> str:
    out = []
    for e in legend:
        look = ", ".join(str(x) for x in (e.get("colour"), e.get("shape"), e.get("symbol")) if x)
        out.append(f"{e.get('mark')}" + (f" ({look})" if look else "") + f" = {e.get('meaning')}")
    return "; ".join(out) or "none found"


def _fold(ws: list[str]) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in ws]


def _flat(s) -> str:
    return re.sub(r"[^a-z0-9*+]", "", norm(str(s or "")))


def _meaning_part(cell: str) -> str:
    """The words a reader wrote as the mark's meaning: after "mark:", or after a printed symbol ("● Not a ...")."""
    if ":" in cell:
        return cell.split(":", 1)[1]
    m = re.match(r"\s*[^\w\s]+\s*(.+)$", cell)
    return m.group(1) if m else cell


def _best(hits: list[tuple]) -> dict | None:
    hits = [(k, e) for k, e in hits if e.get("scale") in SCALE]
    if not hits:
        return None
    top_key = max(k for k, _ in hits)
    top = [e for k, e in hits if k == top_key]
    scales = {e["scale"] for e in top}
    if len(scales) != 1:
        return None  # a tie between entries on different scales: not placed
    meanings = {str(e.get("meaning")) for e in top}
    return {"scale": scales.pop(), "meaning": meanings.pop() if len(meanings) == 1 else None}


def place(cell: str, legend: list[dict]) -> dict | None:
    """Place a mark cell on the shared scale through the document's own legend (both are the model's readings):
    (a) the cell is a printed mark ("NA", "*"); else (b) the cell's meaning words start like a printed meaning (two
    words at least, or a whole meaning); (c) the colour, then the shape, the legend gives for each mark. If (b)
    and (c) disagree the cell is not placed. No bag-of-words overlap: it matched "with" in v1."""
    if not str(cell).strip():
        return None

    def exact(x: str) -> dict | None:
        xf = _flat(x)
        hit = [e for e in legend if xf and xf in {_flat(e.get("mark")), _flat(e.get("symbol"))} - {""}]
        return _best([(1, e) for e in hit]) if hit else None

    whole = exact(cell)
    if whole:
        return whole
    by_head = exact(cell.split(":", 1)[0]) if ":" in cell else None  # the mark the reader wrote before "mark: meaning"
    cm = _fold(tokens(_meaning_part(cell)))
    by_meaning = []
    for e in legend:
        best_run = 0
        for lm in {tuple(_fold(tokens(e.get("meaning") or ""))), tuple(_fold(tokens(_meaning_part(e.get("meaning") or ""))))}:
            run = 0  # the legend may print its own mark before the meaning ("N/A: Not Available ...")
            for x, y in zip(cm, lm):
                if x != y:
                    break
                run += 1
            if run and (run >= 2 or run == len(cm) or run == len(lm)):
                best_run = max(best_run, run)
        if best_run:
            by_meaning.append((best_run, e))
    ct = set(tokens(cell))
    by_mark = []
    for e in legend:
        col = set(tokens(e.get("colour") or ""))
        hit = len(col & ct)
        if hit:
            shp = set(tokens(e.get("shape") or ""))
            by_mark.append(((hit / len(col), hit, len(shp & ct)), e))
    found = [x for x in (_best(by_meaning), by_head, _best(by_mark)) if x]
    if len({x["scale"] for x in found}) > 1:
        return None  # the cell's words and its mark point to different entries: the image decides (settle)
    return next((x for x in found if x.get("meaning")), found[0] if found else None)


# ---------- mark roles, step 2 (DYNAMIC_RULES.md, "Mark roles, step 2"; on for v12 only) ----------
def cell_parts(cell: str) -> list[str]:
    """A mark cell's marks as the reader wrote them: "<mark>: <meaning> | <mark>: <meaning>" (item 1)."""
    if not MARK_ROLES:
        return [cell]
    return [x.strip() for x in str(cell).split(" | ") if x.strip()] or [cell]


def place_cell(cell: str, legend: list[dict]) -> dict | None:
    """The cell's level (item 3): one part is placed as before; with more, the parts placed at a level decide it
    (two different levels: not placed); with none at a level, the first part placed."""
    parts = cell_parts(cell)
    if len(parts) == 1:
        return place(cell, legend)
    got = [place(x, legend) for x in parts]
    lv = [g for g in got if g and g["scale"] != "not_appetite"]
    if len({g["scale"] for g in lv}) > 1:
        return None
    return lv[0] if lv else next((g for g in got if g), None)


def side_marks(cell: str, legend: list[dict]) -> set[str]:
    """A cell's marks placed off the scale (not_appetite), by meaning, when it has more than one part (item 6)."""
    parts = cell_parts(cell)
    if len(parts) == 1:
        return set()
    return {_flat(g.get("meaning")) for g in (place(x, legend) for x in parts) if g and g["scale"] == "not_appetite"}


def mark_roles(guide: str) -> list[dict]:
    """The guide's settled step-1 mark roles (`dyn_marks.py report`, <out>/legend_roles_step1.json); none when off."""
    f = OUT / "legend_roles_step1.json"
    if not MARK_ROLES or not f.exists():
        return []
    return [e for e in (json.loads(f.read_text()).get(guide) or {}).get("settled") or [] if isinstance(e, dict)]


def role_of(part: str, roles: list[dict]) -> dict | None:
    """The settled role a cell part shows (item 4): the mark written before ":" (or the whole part) equal to a role's
    mark or symbol; else the part's meaning equal to a role's meaning. Matched roles that differ: none."""
    head = part.split(":", 1)[0] if ":" in part else part
    hits = [e for e in roles if _flat(head) and _flat(head) in {_flat(e.get("mark")), _flat(e.get("symbol"))} - {""}]
    if not hits and ":" in part:
        pm = _flat(_meaning_part(part))
        hits = [e for e in roles if pm and pm == _flat(e.get("meaning"))]
    kinds = {(e.get("role"), tuple(sorted(e.get("adds") or []))) for e in hits}
    return hits[0] if len(kinds) == 1 else None


def legend_not_levels(guide: str, legend: list[dict], stats: Counter) -> list[dict]:
    """Reading faults batch, item 2 (v13): a legend entry whose settled step-1 roles (matched by mark or symbol, else
    by meaning) are all one role other than level places nothing on the scale. The reader's scale is kept apart."""
    f = OUT / "legend_roles_step1.json"
    if not FIXES13 or not f.exists():
        return legend
    roles = [e for e in (json.loads(f.read_text()).get(guide) or {}).get("settled") or [] if isinstance(e, dict)]
    out = []
    for e in legend:
        keys = {_flat(e.get("mark")), _flat(e.get("symbol"))} - {""}
        hits = [r for r in roles if keys & ({_flat(r.get("mark")), _flat(r.get("symbol"))} - {""})]
        if not hits and _flat(e.get("meaning")):
            hits = [r for r in roles if _flat(r.get("meaning")) == _flat(e.get("meaning"))]
        kinds = {r.get("role") for r in hits}
        if len(kinds) == 1 and kinds != {"level"} and e.get("scale") != "not_appetite":
            e = {**e, "scale": "not_appetite", "role": next(iter(kinds)), "scale_as_read": e.get("scale")}
            stats["legend_entries_not_a_level"] += 1
        out.append(e)
    return out


def covers(role: dict, header: str) -> bool:
    """An adds_line role's scope covers a column (item 4): its scope_quote is the header, or one holds the other (4
    letters at least); or its scope is the whole document and it quotes nothing. Structure only."""
    q, h = _flat(role.get("scope_quote")), _flat(header)
    if q and h:
        return q == h or (min(len(q), len(h)) >= 4 and (q in h or h in q))
    return not q and "whole document" in norm(role.get("scope") or "")


def added_marks(cell: str, col: str, legend: list[dict], roles: list[dict], stats: Counter) -> tuple[list[dict], list[str]]:
    """Items 4-5: the mark entries a cell's adds_line marks add (each with its own lines), and its unexplained marks."""
    if not MARK_ROLES:
        return [], []
    parts, out, odd = cell_parts(cell), [], []
    for part in parts:
        r = role_of(part, roles)
        if r and r.get("role") == "adds_line":
            codes = sorted({c for c in r.get("adds") or [] if valid_line(c)})
            if codes and covers(r, col):
                out.append({"col": col, "cell": part, "scale": "not_appetite", "meaning": r.get("meaning"), "lines": codes,
                            "added_by": r.get("mark")})
                stats["cell_marks_adding_lines"] += 1
            else:
                stats["cell_marks_adds_line_scope_not_matched"] += 1
        elif (r and r.get("role") == "not_explained") or (len(parts) > 1 and not r and not place(part, legend)):
            odd.append(part)
            stats["cell_marks_unexplained"] += 1
    return out, odd


# ---------- checks on one page ----------
def page_check(text: str, p: dict) -> dict:
    """Check blocks, cells, values and scope quotes of one page reply. Returns per-item results, covered and
    leftover text, and the quotes that failed."""
    page = Page(text)
    running = Counter(t for r in p.get("running_text") or [] for t in tokens(str(r)))
    got, failed, res = Counter(), [], {"blocks": {}, "values": {}}
    for b in p.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id"))
        if b.get("kind") == "table":
            t = b.get("table") or {}
            cks = []
            for r in t.get("rows") or []:
                row = []
                for x in (r.get("cells") or []) if isinstance(r, dict) else []:
                    x = str(x)
                    ck = page.check(x) if x.strip() else "empty"
                    if ck == "not_found" and b.get("has_marks"):
                        ck = "visual"  # a mark and its legend meaning are not on the text layer as written
                    if ck in OK:
                        got += Counter(tokens(x))
                    row.append(ck)
                cks.append(row)
            for x in [t.get("title") or ""] + [str(c) for c in t.get("columns") or []]:
                if x.strip() and page.check(x) in OK:
                    got += Counter(tokens(x))
            res["blocks"][bid] = {"cells": cks}
        else:
            ck = page.check(b.get("text") or "")
            if ck in OK:
                got += Counter(tokens(b.get("text") or ""))
            elif ck == "not_found":
                failed.append((bid, (b.get("text") or "")[:300]))
            res["blocks"][bid] = {"check": ck}
        sc = b.get("scope") or {}
        kept = {"states": [], "excluded": [], "limited": [], "lines": []}
        for key in kept:
            for x in sc.get(key) or [] if isinstance(sc, dict) else []:
                if not isinstance(x, dict):
                    continue
                code, q = x.get("code"), x.get("quote") or ""
                qc = page.check(q)
                good = qc in OK and (valid_line(code) if key == "lines" else valid_state(code) and state_named(code, q))
                if good:
                    kept[key].append({"code": code, "quote": q})
                elif qc == "not_found":
                    failed.append((f"{bid}.scope", q[:300]))
        res["blocks"][bid]["scope"] = kept
    for k, v in enumerate(p.get("values") or []):
        if not isinstance(v, dict):
            continue
        ck = page.check(v.get("quote") or "")
        res["values"][k] = ck
        if ck == "not_found":
            failed.append((f"v{k}", (v.get("quote") or "")[:300]))
    page_toks = Counter({w: n for w, n in (page.toks - running).items() if not (len(w) == 1 and w.isalpha())})
    covered = sum(min(n, got[w]) for w, n in page_toks.items())
    total = sum(page_toks.values())
    left = []
    for line in text.splitlines():
        lt = Counter(words(line))
        n = sum(lt.values())
        if n >= 3 and sum(min(c, got[w] + running[w]) for w, c in lt.items()) / n < 0.5:
            left.append(line.strip())
    return {"res": res, "covered": covered, "total": total, "leftover": left, "failed": failed, "visual_page": page.words < 5}


def group_col(t: dict) -> int | None:
    """The column the reader names as the table's group column (v11), found among its headers; else None."""
    g = t.get("group_column") if isinstance(t, dict) else None
    if not isinstance(g, str) or not g.strip():
        return None
    cols = [norm(str(c)) for c in t.get("columns") or []]
    return cols.index(norm(g)) if norm(g) in cols else None


def mark_cols(rows: list[list[str]], skip: int | None = None) -> set[int]:
    """Columns after the first whose values repeat (few distinct values over many rows): the mark columns. The
    rest (class, segment, code) identify the row. Structure only: no word in a cell decides it. skip: the table's
    group column (v11), never a mark column."""
    out = set()
    width = max((len(r) for r in rows), default=0)
    for k in range(1, width):
        if k == skip:
            continue
        vals = [norm(r[k]) for r in rows if k < len(r) and r[k].strip()]
        if len(vals) >= 3 and len(set(vals)) <= max(3, len(vals) // 2):
            out.add(k)
    return out


def row_key(cells: list[str], marks: set[int], skip: int | None = None) -> tuple:
    return tuple(norm(x) for k, x in enumerate(cells) if k not in marks and k != skip)


def tables(p: dict) -> list[dict]:
    return [b for b in p.get("blocks") or [] if isinstance(b, dict) and b.get("kind") == "table" and b.get("has_marks")]


def own_entry(e: dict) -> str:
    """A placed legend entry's own words: its meaning, normalised; else its mark (O1)."""
    return _flat(e.get("meaning")) or _flat(e.get("mark"))


def disagreements(p1: dict, p2: dict, legend: list[dict]) -> list[tuple]:
    """Cells two independent reads give differently: tables matched in order, rows by their identifying cells
    (every non-mark column), mark columns compared on the legend entry when both cells can be placed (own-word
    comparison, DYNAMIC_RULES.md O1, 2026-12-30: on the shared scale "Preferred" and "Eligible" both read "writes")."""
    out = []
    for t1, t2 in zip(tables(p1), tables(p2)):
        r1 = [[str(x) for x in (r.get("cells") or [])] for r in (t1.get("table") or {}).get("rows") or [] if isinstance(r, dict)]
        r2 = [[str(x) for x in (r.get("cells") or [])] for r in (t2.get("table") or {}).get("rows") or [] if isinstance(r, dict)]
        a, b = t1.get("table") or {}, t2.get("table") or {}
        name = a.get("group_column") or b.get("group_column")  # either read naming it is enough to match rows without it
        g1, g2 = group_col({**a, "group_column": name}), group_col({**b, "group_column": name})
        m1 = mark_cols(r1, g1)
        rows2 = {row_key(c, mark_cols(r2, g2), g2): c for c in r2}
        for ri, c1 in enumerate(r1):
            c2 = rows2.get(row_key(c1, m1, g1))
            if not c2:
                continue
            for ci in sorted(m1):
                if ci >= len(c1) or ci >= len(c2):
                    continue
                a, b = c1[ci], c2[ci]
                ea, eb = place_cell(a, legend), place_cell(b, legend)
                sa, sb = (ea or {}).get("scale"), (eb or {}).get("scale")
                if sa and sb:  # the same legend entry, by its own meaning words (else its mark); item 6 side marks
                    same = sa == sb and own_entry(ea) == own_entry(eb) and side_marks(a, legend) == side_marks(b, legend)
                elif sa or sb:
                    same = False  # one read placed it, the other could not: the image decides
                else:
                    same = not (a.strip() or b.strip())  # neither read could place it: the image decides
                if not same:
                    out.append((t1.get("id"), ri, ci, a, b))
    return out


def empty_tables(p: dict) -> list[str]:
    return [str(b.get("id")) for b in p.get("blocks") or [] if isinstance(b, dict) and b.get("kind") == "table"
            and not ((b.get("table") or {}).get("rows") if isinstance(b.get("table"), dict) else None)]


def reread_needed(guide: str) -> dict:
    """Pages to read again (DYNAMIC_RULES.md, version 3, item 1): a table block with no rows, or under 90% of the
    page's words covered by checked blocks (text pages only). Returns page -> what the first reading missed."""
    out = {}
    for i, text in enumerate(pages_of(guide)):
        p = rec(RUNS / guide / f"p{i + 1:03d}.json")
        if not p:
            continue
        c, empty = page_check(text, p), empty_tables(p)
        cov = c["covered"] / c["total"] if c["total"] else 1.0
        if empty or (cov < 0.9 and not c["visual_page"]):
            missed = [f"table {b} was returned with no rows" for b in empty]
            missed += [f"text no block holds: {' '.join(x.split())[:300]}" for x in c["leftover"][:40]]
            if cov < 0.9:
                missed.append(f"only {round(100 * cov)}% of the page's words are in the blocks returned")
            out[i + 1] = missed
    return out


def first_read(guide: str, i: int) -> tuple[dict, str]:
    """The page's first reading: the re-read replaces it when it has no empty table and covers at least as many
    words; otherwise the first read stays."""
    p = rec(RUNS / guide / f"p{i + 1:03d}.json")
    r = rec(RUNS / guide / f"p{i + 1:03d}.reread.json")
    if not r:
        return p, "read"
    text = pages_of_cached(guide)[i]
    if not empty_tables(r) and page_check(text, r)["covered"] >= page_check(text, p)["covered"]:
        return r, "reread"
    return p, "read_kept"


_PAGES = {}


def pages_of_cached(guide: str) -> list[str]:
    if guide not in _PAGES:
        _PAGES[guide] = pages_of(guide)
    return _PAGES[guide]


def issues(guide: str) -> dict:
    texts, legend, out = pages_of(guide), legend_of(guide), {}
    for i, text in enumerate(texts):
        p, _ = first_read(guide, i)
        if not p:
            continue
        c = page_check(text, p)
        p2 = rec(RUNS / guide / f"p{i + 1:03d}.read2.json")
        dis = disagreements(p, p2, legend) if p2 else []
        left_toks = sum(len(words(x)) for x in c["leftover"])
        if (c["leftover"] and left_toks >= 5) or c["failed"] or dis:
            out[str(i + 1)] = {"leftover": c["leftover"], "failed": c["failed"], "disagree": dis}
    (RUNS / guide / "issues.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


# ---------- merge the settle reply into the first read ----------
def merged(guide: str, i: int) -> tuple[dict, dict]:
    base, which = first_read(guide, i)
    p = json.loads(json.dumps(base))
    s = rec(RUNS / guide / f"p{i + 1:03d}.settle.json")
    info = Counter({f"pages_{which}": 1})
    if s:  # a settle reply is applied only to the issues it was asked about (the page may have been read again since)
        f_iss = RUNS / guide / "issues.json"
        now = json.loads(f_iss.read_text()).get(str(i + 1)) if f_iss.exists() else None
        if json.loads((RUNS / guide / f"p{i + 1:03d}.settle.json").read_text()).get("issues") != now:
            info["settle_stale_not_applied"] += 1
            s = {}
    if not p or not s:
        return p, dict(info)
    for fx in s.get("fix_quotes") or []:
        if not isinstance(fx, dict):
            continue
        fid, q = str(fx.get("id")), fx.get("quote")
        if fid.startswith("v") and fid[1:].isdigit() and int(fid[1:]) < len(p.get("values") or []):
            if q:
                p["values"][int(fid[1:])]["quote"] = q
            else:
                p["values"][int(fid[1:])]["dropped_by_settle"] = True
            info["quotes_fixed"] += 1
    for b in s.get("add_blocks") or []:
        if isinstance(b, dict):
            b["id"] = f"s{b.get('id')}"
            b["added_by"] = "settle"
            p.setdefault("blocks", []).append(b)
            info["blocks_added"] += 1
    for v in s.get("add_values") or []:
        if isinstance(v, dict):
            v["added_by"] = "settle"
            p.setdefault("values", []).append(v)
            info["values_added"] += 1
    by_id = {str(b.get("id")): b for b in p.get("blocks") or [] if isinstance(b, dict)}
    for c in s.get("cells") or []:
        try:
            rows = by_id[str(c["table"])]["table"]["rows"]
            rows[int(c["row"])]["cells"][int(c["col"])] = str(c["value"])
            info["cells_decided"] += 1
        except (KeyError, IndexError, TypeError, ValueError):
            info["cells_not_applied"] += 1
    info["unsettled"] += len(s.get("unsettled") or [])
    info["ignored"] += len(s.get("ignore") or [])
    return p, dict(info)


# ---------- territory: the survey's claims, the code checks, then the territory check call ----------
def find_quote(q: str, texts: list[str], page) -> tuple[str, int | None]:
    """A profile quote is checked on the page it names, else on any page."""
    if not q:
        return "missing", None
    page = page if isinstance(page, int) else None
    order = ([page - 1] if page and 0 < page <= len(texts) else []) + list(range(len(texts)))
    best = "not_found"
    for i in order:
        ck = Page(texts[i]).check(q)
        if ck in OK:
            return ck, i + 1
        if ck == "visual":
            best = "visual"
    return best, None


def legend_pages(guide: str, texts: list[str]) -> list[int]:
    """The pages that print the key: every page whose text layer holds a survey legend entry's quote (else the page
    it names), the first three. Not only the first such page: a text layer can hold words the image does not show
    (Penn's cover page carries the key's words under a photo; the key is printed on the odd pages)."""
    pages = set()
    for e in rec(RUNS / guide / "survey.json").get("legend") or []:
        if not isinstance(e, dict):
            continue
        q = e.get("quote") or e.get("meaning") or ""
        found = {i + 1 for i, t in enumerate(texts) if q and Page(t).check(q) in OK}
        if found:
            pages |= found
        elif isinstance(e.get("page"), int) and 0 < e["page"] <= len(texts):
            pages.add(e["page"])
    return sorted(pages)[:3]


def survey_claims(s: dict, texts: list[str]) -> tuple[list[dict], list]:
    """Territory statements from the survey that pass the code checks (quote on the page, the quote names the
    state), each with the level it claims: document (covers the whole document), section, or part. Ids are
    stable for one survey reply."""
    claims, dropped = [], []
    for x in s.get("territory") or []:
        if not isinstance(x, dict):
            continue
        code, q, eff = x.get("code"), x.get("quote") or "", x.get("effect")
        ck, pg = find_quote(q, texts, x.get("page"))
        if not (ck in OK and valid_state(code) and state_named(code, q)) or eff not in EFFECTS:
            dropped.append(("territory", code, eff, ck if ck not in OK else "quote does not name it" if valid_state(code) else "not a code"))
            continue
        cov = str(x.get("covers") or "")
        whole = norm(cov).replace(" ", "_") == "whole_document"
        claims.append({"id": f"t{len(claims) + 1}", "level": "document" if whole else "part", "part": None if whole else cov,
                       "code": code, "printed": x.get("printed"), "effect": eff, "quote": q, "page": pg})
    for sec in s.get("sections") or []:
        if not isinstance(sec, dict) or not sec.get("heading"):
            continue
        pn = sec.get("page") if isinstance(sec.get("page"), int) and 0 < sec["page"] <= len(texts) else None
        if not pn:
            continue
        page = Page(texts[pn - 1])
        for key, eff in SCOPE_KEYS.items():
            for y in sec.get(key) or []:
                if not isinstance(y, dict):
                    continue
                code, q = y.get("code"), y.get("quote") or ""
                if page.check(q) in OK and valid_state(code) and state_named(code, q):
                    claims.append({"id": f"t{len(claims) + 1}", "level": "section", "heading": sec["heading"], "code": code,
                                   "printed": None, "effect": eff, "quote": q, "page": pn})
                else:
                    dropped.append((f"section {sec['heading'][:40]}", code, eff, "quote not on the page or does not name it"))
    return claims, dropped


CHECKS = 3  # the territory check is asked this many times (version 8)
NOT_TERR = ("not_territory", "insured_condition")  # answers that say the statement is not territory (v9)
AGREE = 2  # a verdict is used when at least this many checks give it (v8: 3, all; v8m: 2, the majority)


def passage_claims(guide: str, texts: list[str]) -> tuple[list[dict], dict]:
    """Every territory tag a page read gives one passage (its block scope) or one fact (its states / excluded
    states), as a claim at level "passage" (version 10). Identical tags (same page, code, effect and words) are one
    claim. Returns the claims and, per tag (page, "b"|"v", block id|value index, code, scope key), its claim id.
    Headings are left out: their own scope never labels a chunk."""
    claims, ids, tag_of = [], {}, {}
    for i, text in enumerate(texts):
        p, _ = merged(guide, i)
        if not p:
            continue
        c, page = page_check(text, p), Page(text)
        tags = []
        for b in p.get("blocks") or []:
            if not isinstance(b, dict) or b.get("kind") == "heading":
                continue
            bid = str(b.get("id"))
            sc = c["res"]["blocks"].get(bid, {}).get("scope") or {}
            for key, eff in SCOPE_KEYS.items():
                for x in sc.get(key) or []:
                    tags.append((("b", bid, x["code"], key), x["code"], eff, x["quote"], b.get("text") or x["quote"]))
        for k, v in enumerate(p.get("values") or []):
            if not isinstance(v, dict) or v.get("dropped_by_settle"):
                continue
            q = v.get("quote") or ""
            ck = page.check(q)
            if not (ck in OK or (ck == "visual" and c["visual_page"])):
                continue  # not stored by assemble either
            for src, key, eff in (("states", "states", "applies"), ("excluded_states", "excluded", "excluded")):
                for x in v.get(src) or []:
                    if valid_state(x) and state_named(x, q):
                        tags.append((("v", str(k), x, key), x, eff, q, q))
        for tkey, code, eff, q, txt in tags:
            ident = (i + 1, code, eff, norm(q))
            if ident not in ids:
                ids[ident] = f"p{len(claims) + 1}"
                claims.append({"id": ids[ident], "level": "passage", "text": " ".join(txt.split())[:300], "code": code,
                               "effect": eff, "quote": q, "page": i + 1})
            tag_of[(i + 1, *tkey)] = ids[ident]
    return claims, tag_of


def check_claims(guide: str, s: dict, texts: list[str]) -> tuple[list[dict], list[dict], dict, dict]:
    """What the territory check reads (version 10): every survey claim (version 8), then each passage or fact tag
    whose words were not judged already. A tag with the same page and code as a survey claim, whose words contain or
    are contained in that claim's words, takes that claim's verdict and is not sent. Returns the claims sent, the
    passage claims, the tag map and, per passage claim taking another's verdict, that claim's id."""
    claims, _ = survey_claims(s, texts)
    pcl, tag_of = passage_claims(guide, texts)
    same = {}
    for pc in pcl:
        a = norm(pc["quote"])
        for c in claims:
            b = norm(c["quote"])
            if a and b and c["page"] == pc["page"] and c["code"] == pc["code"] and (a in b or b in a):
                same[pc["id"]] = c["id"]
                break
    return claims + [pc for pc in pcl if pc["id"] not in same], pcl, tag_of, same


def check_file(n: int) -> str:
    return "territory.json" if n == 1 else f"territory.{n}.json"


def agreed_verdicts(guide: str, sent: list[dict]) -> tuple[dict, dict]:
    """Per claim id: the verdict (covers, effect, code_right) at least AGREE of the CHECKS replies give, and the
    claims where no verdict reaches AGREE."""
    replies = []
    for n in range(1, CHECKS + 1):
        f = RUNS / guide / check_file(n)
        rr = json.loads(f.read_text()) if f.exists() else {}
        if not (rr.get("ok") and rr.get("claims") == sent):
            return {}, {}
        replies.append({str(v.get("id")): v for v in (rr.get("parsed") or {}).get("claims") or [] if isinstance(v, dict)})
    agreed, split = {}, {}
    for c in sent:
        vs = [r.get(c["id"]) for r in replies]
        keys = [None if not v else (None, v.get("effect"), None) if v.get("effect") in NOT_TERR else
                (v.get("covers"), v.get("effect"), v.get("code_right")) for v in vs]
        best = max((k for k in keys if k is not None), key=keys.count, default=None)
        if best is not None and keys.count(best) >= AGREE:
            agreed[c["id"]] = vs[keys.index(best)]
        else:
            split[c["id"]] = [(v.get("covers"), v.get("effect"), v.get("code_right")) if v else None for v in vs]
    return agreed, split


def checked_territory(guide: str, s: dict, texts: list[str]) -> dict:
    """The check decides (version 10). A survey claim with an agreed verdict (2 of 3) goes where the check says it
    covers: the whole document, the whole section (when the survey named one), else a part note; with the check's
    effect. Its code is used only when the check says it is right (yes), or limited in unnamed states (US-SOME).
    No agreed verdict: disputed, not used. Passage and fact tags are kept or removed by the same verdicts and only
    ever label their own passage or fact (see checked_own)."""
    claims, dropped = survey_claims(s, texts)
    sent, pcl, tag_of, same = check_claims(guide, s, texts)
    verdicts, split = agreed_verdicts(guide, sent)
    out = {"document": {e: [] for e in EFFECTS}, "sections": {}, "part": [], "disputed": [], "not_territory": [], "insured_condition": [],
           "code_not_confirmed": [], "dropped": dropped, "passage": {}, "tag_of": tag_of}

    def put(lst: list, item: dict) -> None:
        if item["code"] not in [x["code"] for x in lst]:  # one code once (v10)
            lst.append(item)

    def settle(c: dict) -> tuple[str, dict]:
        """(outcome, claim as the check settled it): outcome is a bucket name, or "used"."""
        v = verdicts.get(c["id"])
        if not v:
            return "disputed", {**c, "why": f"the checks disagree: {split[c['id']]}" if c["id"] in split else "not checked"}
        eff = v.get("effect")
        if eff in NOT_TERR:  # not territory, or a condition on the insured (v9): never a scope
            return eff, {**c, "why": v.get("why")}
        if eff not in EFFECTS:
            return "disputed", {**c, "why": f"off-schema effect {eff!r}"}
        right = v.get("code_right")
        if right == "unnamed" and eff == "limited":  # limited in some states the words do not name (v6)
            c = {**c, "code": SOME_US, "code_claimed": c["code"]}
        elif right != "yes":
            return "code_not_confirmed", {**c, "check_code_right": right, "check_effect": eff, "why": v.get("why")}
        return "used", {**c, "effect": eff, "effect_claimed": c["effect"], "covers": v.get("covers"), "why": v.get("why")}

    for c in claims:
        how, c2 = settle(c)
        if how != "used":
            out[how].append(c2)
            continue
        item = {"code": c2["code"], "printed": c2.get("printed"), "quote": c2["quote"], "page": c2["page"]}
        if c2["covers"] == "whole_document":
            put(out["document"][c2["effect"]], item)
        elif c2["covers"] == "whole_section" and c2["level"] == "section":
            key = f"{c2['page']}|{norm(c2['heading'])}"
            put(out["sections"].setdefault(key, {e: [] for e in EFFECTS})[c2["effect"]], item)
        else:
            out["part"].append({**c2, "part": verdicts[c["id"]].get("part") or c2.get("part"), "by": "check"})
    for pc in pcl:
        vid = same.get(pc["id"], pc["id"])
        how, c2 = settle({**pc, "id": vid})
        out["passage"][pc["id"]] = {**pc, "verdict_of": vid, "outcome": how, "kept": {"code": c2["code"], "effect": c2["effect"]}
                                    if how == "used" else None, "why": c2.get("why")}
    return out


def checked_own(terr: dict, page: int, kind: str, ident: str, own: dict) -> dict:
    """A passage's ("b", block id) or fact's ("v", value index) own territory tags as the check settled them
    (version 10): kept under the check's effect, or removed, so its scope falls back to its section, then the
    document. Lines are untouched."""
    new = {"states": [], "excluded": [], "limited": [], "lines": own.get("lines") or []}
    target = {"applies": "states", "excluded": "excluded", "limited": "limited"}
    for key in ("states", "excluded", "limited"):
        for x in own.get(key) or []:
            pid = terr["tag_of"].get((page, kind, ident, x["code"], key))
            kept = (terr["passage"].get(pid) or {}).get("kept") if pid else None
            if kept and kept["code"] not in [y["code"] for y in new[target[kept["effect"]]]]:
                new[target[kept["effect"]]].append({"code": kept["code"], "quote": x["quote"]})
    return new


def section_line_claims(s: dict, texts: list[str]) -> list[dict]:
    """Section-level line claims from the survey whose quote is on the section's page. Ids are stable for one survey."""
    out = []
    for sec in s.get("sections") or []:
        if not isinstance(sec, dict) or not sec.get("heading"):
            continue
        pn = sec.get("page") if isinstance(sec.get("page"), int) and 0 < sec["page"] <= len(texts) else None
        if not pn:
            continue
        page = Page(texts[pn - 1])
        for y in sec.get("lines") or []:
            if isinstance(y, dict) and valid_line(y.get("code")) and page.check(y.get("quote") or "") in OK:
                out.append({"id": f"l{len(out) + 1}", "heading": sec["heading"], "code": y["code"], "quote": y.get("quote"), "page": pn})
    return out


def checked_section_lines(guide: str, s: dict, texts: list[str]) -> tuple[dict, list]:
    """A section line spreads only when the section-lines check says the whole section is about it."""
    claims = section_line_claims(s, texts)
    verdicts = {}
    f = RUNS / guide / "section_lines.json"
    if f.exists():
        rr = json.loads(f.read_text())
        if rr.get("ok") and rr.get("claims") == claims:
            verdicts = {str(v.get("id")): v for v in (rr.get("parsed") or {}).get("claims") or [] if isinstance(v, dict)}
    kept, report = {}, []
    for c in claims:
        v = verdicts.get(c["id"]) or {}
        ok = v.get("covers") == "whole_section"
        report.append((c["heading"][:50], c["code"], c["quote"][:60], v.get("covers") or "not checked", "kept" if ok else "dropped"))
        if ok:
            kept.setdefault(f"{c['page']}|{norm(c['heading'])}", []).append({"code": c["code"], "quote": c["quote"]})
    return kept, report


def document_line_claims(s: dict, texts: list[str]) -> list[dict]:
    """The document's lines as the profile keeps them (a valid code whose quote is found on its page), one claim
    each; none unless there are two or more codes (one line already passes down). Ids are stable for one survey."""
    out, seen = [], set()
    for x in s.get("lines") or []:
        if isinstance(x, dict) and valid_line(x.get("code")) and x["code"] not in seen:
            ck, pg = find_quote(x.get("quote") or "", texts, x.get("page"))
            if ck in OK:
                seen.add(x["code"])
                out.append({"id": f"d{len(out) + 1}", "code": x["code"], "printed": x.get("printed"), "quote": x.get("quote"), "page": pg})
    return out if len(out) >= 2 else []


def doclines_file(n: int) -> str:
    return "document_lines.json" if n == 1 else f"document_lines.{n}.json"


def checked_document_lines(guide: str, s: dict, texts: list[str]) -> tuple[list[str], list]:
    """The lines at least AGREE of the CHECKS replies say cover the whole document; a report row per line."""
    claims = document_line_claims(s, texts)
    votes = {c["id"]: [] for c in claims}
    for n in range(1, CHECKS + 1):
        f = RUNS / guide / doclines_file(n)
        rr = json.loads(f.read_text()) if f.exists() else {}
        if not (rr.get("ok") and rr.get("claims") == claims):
            continue
        got = {str(v.get("id")): str(v.get("covers")) for v in (rr.get("parsed") or {}).get("lines") or [] if isinstance(v, dict)}
        for c in claims:
            votes[c["id"]].append(got.get(c["id"], "no answer"))
    kept, report = [], []
    for c in claims:
        ok = votes[c["id"]].count("whole_document") >= AGREE
        if ok:
            kept.append(c["code"])
        report.append({"code": c["code"], "quote": c["quote"], "page": c["page"], "verdicts": votes[c["id"]] or ["not checked"],
                       "kept": ok})
    return kept, report


def column_lines(guide: str) -> dict:
    """Mark-column header -> line codes, from the column_lines call; only headers that were sent, codes from the
    shared vocabulary."""
    f = RUNS / guide / "column_lines.json"
    if not f.exists():
        return {}
    rr = json.loads(f.read_text())
    sent = {norm(h) for h in rr.get("headers") or []}
    out = {}
    for v in (rr.get("parsed") or {}).get("columns") or [] if rr.get("ok") else []:
        if isinstance(v, dict) and norm(str(v.get("header") or "")) in sent:
            codes = [c for c in v.get("codes") or [] if valid_line(c)]
            if codes:
                out[norm(v["header"])] = sorted(set(codes))
    return out


def column_added(guide: str) -> dict:
    """Mark roles, step 2, item 7: the lines the column-lines call says a mark in a column's cells adds (report only)."""
    f = RUNS / guide / "column_lines.json"
    rr = json.loads(f.read_text()) if f.exists() else {}
    return {v["header"]: v["added_by_mark"] for v in (rr.get("parsed") or {}).get("columns") or [] if rr.get("ok")
            and isinstance(v, dict) and v.get("added_by_mark")}


def mark_headers(guide: str) -> list[tuple[str, str]]:
    """Every mark-column header in the document's marked tables (first readings), with one row label of its table."""
    seen = {}
    for i in range(len(pages_of_cached(guide))):
        p, _ = first_read(guide, i)
        for b in tables(p):
            t = b.get("table") or {}
            rows = [[str(x) for x in r.get("cells") or []] for r in t.get("rows") or [] if isinstance(r, dict)]
            cols = [str(c) for c in t.get("columns") or []]
            label = next((r[0] for r in rows if r and r[0].strip()), "")
            for k in sorted(mark_cols(rows, group_col(t))):
                if k < len(cols) and cols[k].strip():
                    seen.setdefault(norm(cols[k]), (cols[k], label))
    return sorted(seen.values())


def profile(s: dict, texts: list[str], terr: dict) -> dict:
    prof, dropped = {}, []
    for k in ("title", "program", "audience", "effective_date"):
        f = s.get(k) or {}
        if isinstance(f, dict) and f.get("value"):
            ck, pg = find_quote(f.get("quote") or "", texts, f.get("page"))
            if ck in OK:
                prof[k] = {"value": f["value"], "quote": f.get("quote"), "page": pg}
            else:
                dropped.append((k, f.get("value"), ck))
        prof.setdefault(k, {"value": "not stated"})
    lines = []
    for x in s.get("lines") or []:
        if isinstance(x, dict) and valid_line(x.get("code")):
            ck, pg = find_quote(x.get("quote") or "", texts, x.get("page"))
            if ck in OK and x["code"] not in [l["code"] for l in lines]:
                lines.append({"code": x["code"], "printed": x.get("printed"), "quote": x.get("quote"), "page": pg})
            elif ck not in OK:
                dropped.append(("line", x.get("code"), ck))
    prof["lines"] = lines
    d = terr["document"]
    prof["territory"] = {"applies_in": d["applies"], "excluded": d["excluded"], "limited": d["limited"],
                         "part": terr["part"], "disputed": terr["disputed"], "not_territory_by_check": terr["not_territory"],
                         "code_not_confirmed": terr["code_not_confirmed"], "insured_condition": terr["insured_condition"],
                         "passage_tags": list(terr["passage"].values())}
    prof["not_territory"] = [x for x in s.get("not_territory") or [] if isinstance(x, dict)]
    prof["what_it_is"] = s.get("what_it_is")
    prof["dropped"] = dropped + terr["dropped"]
    return prof


def section_scopes(s: dict, texts: list[str], terr: dict, sec_lines: dict) -> list[dict]:
    out = []
    for x in s.get("sections") or []:
        if not isinstance(x, dict) or not x.get("heading"):
            continue
        pn = x.get("page") if isinstance(x.get("page"), int) and 0 < x["page"] <= len(texts) else None
        lines = sec_lines.get(f"{pn}|{norm(x['heading'])}", [])
        t = terr["sections"].get(f"{pn}|{norm(x['heading'])}", {e: [] for e in EFFECTS})
        out.append({"heading": x["heading"], "page": pn, "states": t["applies"], "excluded": t["excluded"], "limited": t["limited"], "lines": lines})
    return out


def resolve(own: dict, sec: dict | None, prof: dict) -> dict:
    """Scope for one chunk or value: its own words, then its section, then the document, else not stated.
    "limited" is carried the same way but as a note: it never stops the search for where something applies."""
    st = {"states": [], "excluded": [], "limited": [], "state_source": "not_stated", "state_quotes": [], "lines": [], "line_source": "not_stated"}
    doc = {"states": prof["territory"]["applies_in"], "excluded": prof["territory"]["excluded"], "limited": prof["territory"]["limited"]}
    levels = (("own", own), ("section", sec or {}), ("document", doc))
    quotes = set()
    for src, sc in levels:
        if sc.get("states") or sc.get("excluded"):
            st.update(states=[x["code"] for x in sc.get("states", [])], excluded=[x["code"] for x in sc.get("excluded", [])], state_source=src)
            quotes |= {x["quote"] for x in sc.get("states", []) + sc.get("excluded", [])}
            break
    for src, sc in levels:
        if sc.get("limited"):
            st.update(limited=[x["code"] for x in sc["limited"]], limited_source=src)
            quotes |= {x["quote"] for x in sc["limited"]}
            break
    st["state_quotes"] = sorted(quotes)
    if own.get("lines"):
        st.update(lines=sorted({x["code"] for x in own["lines"]}), line_source="own")
    elif sec and sec.get("lines"):
        st.update(lines=sorted({x["code"] for x in sec["lines"]}), line_source="section")
    elif len({x["code"] for x in prof["lines"]}) == 1:
        st.update(lines=[prof["lines"][0]["code"]], line_source="document")
    elif prof.get("lines_whole_document"):  # the document-lines check, 2 of 3 (only under DOC_LINES)
        st.update(lines=sorted(prof["lines_whole_document"]), line_source="document")
    return st


# ---------- assemble ----------
SCALE_WORDS = {"writes": "writes", "refers": "refer", "does_not_write": "does not write", "not_stated": "not stated", "not_appetite": ""}


def numbers(s: str) -> set[str]:
    return {re.sub(r"[,$]", "", x).rstrip(".,") for x in re.findall(r"\d[\d,.]*", s or "")}


def scope_lines(scope: dict) -> list[str]:
    out = []
    if scope["lines"]:
        out.append(f"Line: {', '.join(scope['lines'])}")
    if scope["states"] or scope["excluded"]:
        out.append(f"Where: {', '.join(scope['states']) or '-'}" + (f"; not in {', '.join(scope['excluded'])}" if scope["excluded"] else ""))
    if scope["limited"]:
        out.append(f"Limited in: {', '.join(scope['limited'])}")
    return out


HEAD_ALL = os.environ.get("DYN_HEAD_LEVELS") == "all"  # heading line: the whole section path, not its last two levels
# (DYNAMIC_RULES.md, "Full heading path", 2026-12-29; default off = v11)


def assemble(guide: str) -> dict:
    meta, texts = GUIDES[guide], pages_of(guide)
    s, legend = rec(RUNS / guide / "survey.json"), legend_of(guide)
    terr = checked_territory(guide, s, texts)
    sec_lines, sec_line_report = checked_section_lines(guide, s, texts)
    col_lines = column_lines(guide)
    prof, secs = profile(s, texts, terr), section_scopes(s, texts, terr, sec_lines)
    prof["section_lines"] = sec_line_report
    prof["column_lines"] = col_lines
    if DOC_LINES:
        prof["lines_whole_document"], prof["document_lines_check"] = checked_document_lines(guide, s, texts)
    roles = mark_roles(guide)
    if MARK_ROLES:
        prof["column_added_by_mark"] = column_added(guide)
        prof["mark_roles_used"] = [{k: e.get(k) for k in ("mark", "symbol", "role", "adds", "scale", "meaning", "scope", "scope_quote", "agree")}
                                   for e in roles if e.get("role") != "level"]
    title = prof["title"]["value"] if prof["title"]["value"] != "not stated" else guide
    sec_by_head = {}
    for x in secs:
        sec_by_head.setdefault((x["page"], norm(x["heading"])), x)
    chunks, params, stats = [], [], Counter()
    legend = legend_not_levels(guide, legend, stats)
    stack, current = [], None
    prev_last = None  # (column headers, group column, group in force at its end) of the previous page's last table (v11)
    for i, text in enumerate(texts):
        p, info = merged(guide, i)
        stats.update(info)
        page_last = None
        if not p:
            stats["pages_unread"] += 1
            prev_last = None
            continue
        side = {}  # block id -> (title of the box that holds it, that title's section scope) (v11)
        for b in p.get("blocks") or []:
            if isinstance(b, dict) and b.get("kind") == "heading" and b.get("side") in (True, "true"):
                hit = sec_by_head.get((i + 1, norm(b.get("text") or "")))
                held = [str(h) for h in b.get("holds") or [] if str(h) != str(b.get("id"))]
                for h in held:
                    side.setdefault(h, (b.get("text") or "", hit))
                stats["side_headings"] += 1
                stats["side_blocks_held"] += len(held)
        c = page_check(text, p)
        stats["words_total"] += c["total"]
        stats["words_covered"] += c["covered"]
        res = c["res"]
        bmap = {}
        seen_heading = False  # a heading block has appeared on this page (IAT fault 2, 2026-12-31)
        for b in p.get("blocks") or []:
            if not isinstance(b, dict):
                continue
            bid, kind = str(b.get("id")), b.get("kind")
            r = res["blocks"].get(bid, {})
            own = checked_own(terr, i + 1, "b", bid, r.get("scope") or {})  # as the check settled it (v10)
            if kind == "heading" and (b.get("side") in (True, "true") or bid in side):
                stats["headings_kept_off_stack"] += 1  # a box title, or a heading inside a box: never on the stack (v11)
                continue
            if kind == "heading":
                seen_heading = True
                lvl = int(b.get("level") or 1) if str(b.get("level") or "1").isdigit() else 1
                stack = [x for x in stack if x[0] < lvl] + [(lvl, b.get("text") or "")]
                hit = sec_by_head.get((i + 1, norm(b.get("text") or "")))
                if hit:
                    current = hit
                continue
            if kind == "table" and bid not in side and not seen_heading:
                # A table before any heading on its page, titled as a section the survey names on this page, starts
                # that section: the heading carried over the page break gives way (DYNAMIC_RULES "IAT faults", I1).
                ttl = str((b.get("table") or {}).get("title") or "")
                hit = sec_by_head.get((i + 1, norm(ttl))) if ttl else None
                if hit and not (stack and norm(stack[-1][1]) == norm(ttl)):
                    lvl = stack[-1][0] if stack else 1
                    stack = [x for x in stack if x[0] < lvl] + [(lvl, ttl)]
                    current = hit
                    stats["tables_title_starts_section"] += 1
            path = [x[1] for x in stack if norm(x[1]) != norm(title)]
            sec = current
            if bid in side:  # inside a box: the box's title is its own last heading, and only its (v11)
                path, sec = path + [side[bid][0]], side[bid][1] or current
            head = f"{meta['carrier']} — {title}" + (f" › {' › '.join(path if HEAD_ALL else path[-2:])}" if path else "")
            scope = resolve(own, sec, prof)
            bmap[bid] = (scope, path, head, side[bid][1] if bid in side else None)  # a box's own section scope (v11)
            base = {"guide": guide, "carrier": meta["carrier"], "page": i + 1, "section_path": path, **scope,
                    "about": b.get("about"), "visual_only": c["visual_page"]}
            if kind == "table":
                t = b.get("table") or {}
                cols = [str(x) for x in t.get("columns") or []]
                all_rows = [[str(x) for x in (r.get("cells") or [])] for r in t.get("rows") or [] if isinstance(r, dict)]
                gk = group_col(t)  # the reader's group column (v11), if it is one of the headers
                if gk is None and t.get("group_column"):
                    stats["group_column_not_a_header"] += 1
                heads = tuple(norm(x) for x in cols)
                cont = prev_last is not None and prev_last[0] == heads  # the previous page's last table goes on here
                if gk is None and cont and prev_last[1] is not None:
                    gk = prev_last[1]  # same headers: the group column named there (v11)
                    stats["group_column_from_previous_page"] += 1
                mcols = mark_cols(all_rows, gk) if b.get("has_marks") else set()
                row_lines = sorted({c for k in mcols if k < len(cols) for c in col_lines.get(norm(cols[k]), [])})
                if row_lines:  # the table's own columns say which lines its marks are about (version 3, item 2)
                    tscope = resolve({**own, "lines": [{"code": c, "quote": c} for c in row_lines]}, sec, prof)
                    tscope["line_source"] = "columns"
                    base = {**base, **tscope}
                    scope = tscope
                group = None
                run = prev_last[2] if gk is not None and cont else None  # carried from the previous page
                run_src = "page" if run else None
                if gk is not None:
                    stats["tables_group_column"] += 1
                for ri, row in enumerate(t.get("rows") or []):
                    cells = [str(x) for x in (row.get("cells") or [])] if isinstance(row, dict) else []
                    filled = [x for x in cells if x.strip()]
                    if len(filled) == 1 and cells and cells[0].strip():
                        group = cells[0]
                        continue
                    if not filled:
                        continue
                    rpath, rhead = path, head
                    if gk is not None:
                        gcell = cells[gk].strip() if gk < len(cells) else ""
                        if gcell:
                            run, run_src = cells[gk], "own"
                            stats["rows_group_own"] += 1
                        elif run:
                            stats["rows_group_carried_from_page" if run_src == "page" else "rows_group_carried_in_table"] += 1
                        else:
                            stats["rows_group_none"] += 1
                        if run:  # the row's section is its group, not the heading path (v11)
                            rpath, rhead = [run], f"{meta['carrier']} — {title} › {run}"
                    parts, marks, about, added = [], [], [], []
                    for k, x in enumerate(cells):
                        if not x.strip():
                            continue
                        name = cols[k] if k < len(cols) else ""
                        if k in mcols:
                            pl = place_cell(x, legend)
                            m = {"col": name, "cell": x, "scale": pl["scale"] if pl else "not_settled", "meaning": (pl or {}).get("meaning"),
                                 "lines": col_lines.get(norm(name), [])}
                            more, odd = added_marks(x, name, legend, roles, stats)
                            if odd:
                                m["unexplained"] = odd
                            marks.append(m)
                            added += more
                            extra = f" = {m['meaning']}" if m["meaning"] and norm(m["meaning"]) not in norm(x) else ""
                            parts.append((f"{name}: {x}" if name else x) + extra)
                        else:
                            about.append(f"{name}: {x}" if name else x)
                            parts.append(f"{name}: {x}" if name else x)
                    marks += added  # item 4: each added line is a mark entry of its own; the level entry keeps its column's lines
                    rscope = scope
                    if FIXES13 and row_lines:  # item 3 (v13): only the mark columns this row has a mark in
                        mine = sorted({c for m in marks for c in m["lines"]})
                        if mine != scope["lines"]:
                            rscope = {**scope, "lines": mine} if mine else \
                                {**scope, **{k: v for k, v in resolve(own, sec, prof).items() if k in ("lines", "line_source")}}
                            stats["rows_lines_narrowed" if mine else "rows_lines_without_columns"] += 1
                    if added:  # the row's lines: its table's column lines plus the codes its cells add
                        rscope = {**rscope, "lines": sorted(set(rscope["lines"]) | {c for m in added for c in m["lines"]}),
                                  "line_source": "columns_and_marks"}
                        stats["rows_with_added_lines"] += 1
                    ctx = rhead + (f" › {t.get('title')}" if t.get("title") else "") + (f" › {group}" if group else "")
                    ref = f"{guide}:p{i + 1}.{bid}.r{ri + 1}"
                    row_cells = [x for k, x in enumerate(cells) if k not in mcols and k != gk and x.strip()]
                    chunks.append({**base, **rscope, "section_path": rpath, "ref": ref, "kind": "table_row", "row_label": " | ".join(row_cells),
                                   "row_cells": row_cells, "marks": marks, "text": f"{ctx}\n" + " | ".join(parts)})
                    stats["chunks_table_row"] += 1
                    placed = [m for m in marks if m["scale"] != "not_settled"]
                    if placed:  # one card per row of a marked table (the pilot's row cards), from the document's own legend
                        levels = []
                        for m in marks:
                            if m["scale"] == "not_settled":
                                levels.append(f"{m['col'] or 'column'}: {m['cell']} (not placed)")
                            else:
                                sw = SCALE_WORDS.get(m["scale"], "")
                                levels.append(f"{m['col'] or 'column'}: {m['meaning'] or m['cell']}" + (f" ({sw})" if sw else ""))
                        card = f"{ctx}\n[marks by column] " + "; ".join(about) + "\n" + "\n".join(levels + scope_lines(rscope)) + \
                               f'\nPrinted row: "{" | ".join(cells)}"'
                        params.append({"guide": guide, "carrier": meta["carrier"], "page": i + 1, "ref": f"{ref}.card", "kind": "row_card",
                                       "parameter": None, "value": None, "check": "row", "section_path": rpath, **rscope, "text": card})
                        stats["row_cards"] += 1
                page_last = (heads, gk, run if gk is not None else None)
            else:
                ck = r.get("check")
                if ck in OK or (ck == "visual" and c["visual_page"]):
                    chunks.append({**base, "ref": f"{guide}:p{i + 1}.{bid}", "kind": kind, "check": ck, "added_by": b.get("added_by"),
                                   "text": f"{head}\n{b.get('text') or ''}"})
                    stats["chunks_text"] += 1
                else:
                    stats[f"blocks_not_stored_{ck}"] += 1
        for k, v in enumerate(p.get("values") or []):
            if not isinstance(v, dict) or v.get("dropped_by_settle"):
                continue
            ck = Page(text).check(v.get("quote") or "")
            if not (ck in OK or (ck == "visual" and c["visual_page"])):
                stats[f"values_not_stored_{ck}"] += 1
                continue
            q = v.get("quote") or ""
            own = {"states": [{"code": x, "quote": q} for x in v.get("states") or [] if valid_state(x) and state_named(x, q)],
                   "excluded": [{"code": x, "quote": q} for x in v.get("excluded_states") or [] if valid_state(x) and state_named(x, q)],
                   "limited": [],
                   "lines": [{"code": x, "quote": q} for x in v.get("lines") or [] if valid_line(x)]}
            own = checked_own(terr, i + 1, "v", str(k), own)  # as the check settled it (v10)
            bscope, path, head, bsec = bmap.get(str(v.get("block")), (None, [], f"{meta['carrier']} — {title}", None))
            if own["states"] or own["excluded"] or own["limited"] or own["lines"]:
                scope = resolve(own, bsec or current, prof)
            elif bscope:
                scope = bscope
            else:
                scope = resolve({}, current, prof)
            stmt = str(v.get("statement") or "").strip()
            if stmt and not numbers(stmt) <= numbers(q):
                stats["statements_dropped_number"] += 1  # a number the quote does not print
                stmt = ""
            elif stmt:
                stats["statements_kept"] += 1
            card = [f"{v.get('parameter')}: {v.get('value')}"] + ([stmt] if stmt else [])
            if v.get("applies_to"):
                card.append(f"Applies to: {v['applies_to']}")
            card += scope_lines(scope)
            card.append(f'Printed: "{q}"')
            params.append({"guide": guide, "carrier": meta["carrier"], "page": i + 1, "ref": f"{guide}:p{i + 1}.v{k}", "kind": "value",
                           "parameter": v.get("parameter"), "value": v.get("value"), "statement": stmt or None, "number": v.get("number"),
                           "number_max": v.get("number_max"), "unit": v.get("unit"), "operator": v.get("operator"),
                           "applies_to": v.get("applies_to"), "quote": q, "check": ck, "added_by": v.get("added_by"),
                           "section_path": path, **scope, "text": f"{head}\n" + "\n".join(card)})
            stats["params"] += 1
        prev_last = page_last  # only the page just before can pass its group on (v11)
    stats["coverage_pct"] = round(100 * stats["words_covered"] / max(stats["words_total"], 1), 1)
    OUT.mkdir(exist_ok=True)
    doc = {"guide": guide, "carrier": meta["carrier"], "profile": prof, "sections": secs, "legend": legend,
           "parameters_named": s.get("parameters") or [], "chunks": chunks, "params": params, "stats": dict(stats)}
    (OUT / f"{guide}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return doc


# ---------- gate ----------
# Everything below is the yardstick (DYNAMIC_RULES.md, version 4, test-only rule): truth files, the G3 column map,
# the Hartford footer pattern. Nothing above this line may read any of it.
FOOTER = re.compile(r"in arizona, california, new hampshire, texas,? and washington|by hartford fire insurance company", re.I)
def grid(doc: dict, cols: dict) -> dict:
    out = {}
    for ch in doc["chunks"]:
        for m in ch.get("marks") or []:
            lob = cols.get(m["col"].strip())
            if lob:
                for lab in ch.get("row_cells") or [ch["row_label"]]:
                    out[(norm(lab), lob)] = (m["scale"], m["cell"], m.get("meaning"))
    return out


def score(doc: dict, truth_file: str, cols: dict, old_fn) -> dict:
    to_scale = {"target": "writes", "acceptable": "writes", "restricted": "refers", "declined": "does_not_write"}
    truth = {}
    for l in open(HERE.parent / truth_file):
        parts = l.rstrip("\n").split("|")
        truth[(norm(parts[-3]), parts[-2])] = parts[-1]
    g, c, wrong, by_entry = grid(doc, cols), Counter(), [], Counter()
    for key, want in truth.items():
        if key not in g:
            c["not_found"] += 1
            continue
        got, cell, mean = g[key]
        if got == "not_settled":
            c["unsettled"] += 1
        elif got == to_scale[want]:
            c["right"] += 1
        else:
            c["wrong"] += 1
            wrong.append((key, cell, got, want))
            by_entry[f"{mean or '(no single meaning) ' + cell} -> {got}, truth {want}"] += 1
        o = old_fn(cell)
        c["old_right" if o == want else "old_unreadable" if o is None else "old_wrong"] += 1
    return {"counts": dict(c), "truth_cells": len(truth), "wrong_by_legend_entry": dict(by_entry.most_common(12)), "wrong_examples": wrong[:10]}


def dev_numbers() -> dict:
    ids = ",".join(f"'{g['source_id']}'" for g in GUIDES.values())
    sql = ("select json_object_agg(source_id, row_to_json(x)) from (select c.source_id, count(*) n, "
           "count(*) filter (where c.jurisdiction_mode not in ('unknown','varies_unspecified')) stated, "
           "count(*) filter (where cardinality(v.lob_codes) > 0) with_line from chunk_ledger c "
           f"left join vector_store v on v.chunk_id = c.chunk_id and v.embedding_version = 'e3' where c.state='live' and c.source_id in ({ids}) group by 1) x")
    out = subprocess.run(["docker", "exec", "aravali-postgres-1", "psql", "-U", "postgres", "-d", "aravali", "-Atc", sql],
                         capture_output=True, text=True, check=True).stdout.strip()
    by_src = json.loads(out or "{}")
    return {g: by_src.get(m["source_id"], {}) for g, m in GUIDES.items()}


def gate() -> None:
    sys.path.insert(0, str(HERE.parent))
    from compare_readers import amtrust_level
    from penn_check import level as penn_level
    docs = {g: json.loads((OUT / f"{g}.json").read_text()) for g in GUIDES if (OUT / f"{g}.json").exists()}
    report = {}
    # G1: every stored item's quote is on its page (text-layer pages); visual-only items and row cards counted apart
    g1 = Counter()
    for d in docs.values():
        for ch in d["chunks"]:
            if ch["kind"] != "table_row":
                g1["visual_only" if ch.get("visual_only") else "ok" if ch.get("check") in OK else "BAD"] += 1
        for v in d["params"]:
            g1["row_cards" if v["check"] == "row" else "visual_only" if v["check"] == "visual" else "ok" if v["check"] in OK else "BAD"] += 1
    report["G1"] = {"pass": g1["BAD"] == 0, **g1}
    # G2: coverage per guide
    cov = {g: d["stats"].get("coverage_pct") for g, d in docs.items()}
    report["G2"] = {"pass": all((v or 0) >= 95 for v in cov.values()), "coverage_pct": cov}
    # G3: grids against truth, on the stored scale
    pn = score(docs["penn_national"], "penn_truth.psv", {"GL": "GL", "BOP": "BOP", "Auto": "AUTO", "WC": "WC"}, penn_level)
    am = score(docs["amtrust_bop"], "amtrust_truth.psv", {"BOP": "BOP", "WC": "WC", "UMB": "UMB", "AUTO": "AUTO", "IM": "IM", "Cyber": "CYBER"}, amtrust_level)
    report["G3"] = {"pass": pn["counts"].get("wrong", 0) == 0 and am["counts"].get("wrong", 0) == 0, "penn": pn, "amtrust": am}
    # G4: the Hartford footer never states a state
    bad = []
    for g in ("hartford_dental", "hartford_auto_services", "hartford_artisan_ca", "hartford_fl"):
        d = docs.get(g)
        if not d:
            continue
        t = d["profile"]["territory"]
        for x in t["applies_in"] + t["excluded"] + t["limited"]:
            if FOOTER.search(x["quote"]):
                bad.append((g, "document", x["code"]))
        for x in d["sections"]:
            for y in x["states"] + x["excluded"] + x["limited"]:
                if FOOTER.search(y["quote"]):
                    bad.append((g, f"section {x['heading']}", y["code"]))
        for item in d["chunks"] + d["params"]:
            if any(FOOTER.search(q) for q in item.get("state_quotes") or []):
                bad.append((g, item["ref"], item["states"] + item["excluded"] + item["limited"]))
    report["G4"] = {"pass": not bad, "footer_states": bad}
    # G5: document territory, for the hand check
    report["G5_for_hand_check"] = {g: {k: [(x["code"], x["quote"]) for x in d["profile"]["territory"][k]] for k in ("applies_in", "excluded", "limited")} |
                                   {"part": [(x["code"], x["effect"], x.get("part"), x["quote"][:120]) for x in d["profile"]["territory"]["part"]],
                                    "disputed": [(x["code"], x["effect"], x.get("check_effect"), x["quote"][:120], x.get("why")) for x in d["profile"]["territory"]["disputed"]],
                                    "not_territory_by_check": [(x["code"], x["quote"][:120], x.get("why")) for x in d["profile"]["territory"]["not_territory_by_check"]],
                                    "insured_condition": [(x["code"], x["level"], x["quote"][:120], x.get("why"))
                                                          for x in d["profile"]["territory"].get("insured_condition") or []],
                                    "code_not_confirmed": [(x["code"], x["level"], x["effect"], x["quote"][:120], x.get("why"))
                                                           for x in d["profile"]["territory"].get("code_not_confirmed") or []],
                                    "sections": [(x["heading"], [y["code"] for y in x["states"]], [y["code"] for y in x["excluded"]], [y["code"] for y in x["limited"]])
                                                 for x in d["sections"] if x["states"] or x["excluded"] or x["limited"]]}
                                   for g, d in docs.items()}
    # for a person's quick check: every legend entry and where the model placed it
    report["legend_for_person_check"] = {g: [(e.get("mark"), e.get("colour"), e.get("meaning"), e.get("scale"), e.get("why")) for e in d["legend"]]
                                         for g, d in docs.items() if d["legend"]}
    # reported: scope and lines, dev today vs new
    dev = dev_numbers()
    rows = {}
    for g, d in docs.items():
        n = len(d["chunks"]) or 1
        rows[g] = {"dev_chunks": dev[g].get("n"), "dev_stated_pct": round(100 * (dev[g].get("stated") or 0) / max(dev[g].get("n") or 1, 1), 1),
                   "dev_with_line": dev[g].get("with_line"), "new_chunks": len(d["chunks"]),
                   "new_stated_pct": round(100 * sum(1 for c in d["chunks"] if c["state_source"] != "not_stated") / n, 1),
                   "new_state_source": dict(Counter(c["state_source"] for c in d["chunks"])),
                   "new_limited": sum(1 for c in d["chunks"] if c["limited"]),
                   "new_with_line_pct": round(100 * sum(1 for c in d["chunks"] if c["lines"]) / n, 1),
                   "new_line_source": dict(Counter(c["line_source"] for c in d["chunks"])),
                   "section_lines": d["profile"].get("section_lines"), "column_lines": d["profile"].get("column_lines"),
                   "pages": {k: d["stats"].get(k, 0) for k in ("pages_read", "pages_reread", "pages_read_kept")},
                   "params": d["stats"].get("params", 0), "row_cards": d["stats"].get("row_cards", 0), "parameters_named": len(d["parameters_named"]),
                   "statements": {k: d["stats"].get(k, 0) for k in ("statements_kept", "statements_dropped_number")},
                   "settle": {k: d["stats"].get(k, 0) for k in ("blocks_added", "values_added", "quotes_fixed", "cells_decided", "unsettled")}}
    report["by_guide"] = rows
    (OUT / "gate.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    for k in ("G1", "G2", "G3", "G4"):
        print(k, "PASS" if report[k]["pass"] else "FAIL", json.dumps({x: y for x, y in report[k].items() if x != "pass"}, default=str)[:1500])
    print("G5 (hand check):")
    for g, v in report["G5_for_hand_check"].items():
        print(f"  {g}: {json.dumps(v, ensure_ascii=False)}")
    print("legend (person check):")
    for g, v in report["legend_for_person_check"].items():
        for e in v:
            print(f"  {g}: {e}")
    print("by guide:")
    for g, r in rows.items():
        print(f"  {g}: {r}")


if __name__ == "__main__":
    step = sys.argv[1]
    guides = list(GUIDES) if len(sys.argv) < 3 or sys.argv[2] == "all" else sys.argv[2].split(",")
    if step == "issues":
        tot = Counter()
        for g in guides:
            iss = issues(g)
            tot["pages"] += len(iss)
            tot["leftover_lines"] += sum(len(x["leftover"]) for x in iss.values())
            tot["failed"] += sum(len(x["failed"]) for x in iss.values())
            tot["disagree"] += sum(len(x["disagree"]) for x in iss.values())
            print(g, len(iss), "pages")
        print(dict(tot))
    elif step == "assemble":
        for g in guides:
            d = assemble(g)
            print(g, {k: d["stats"].get(k) for k in ("coverage_pct", "chunks_text", "chunks_table_row", "params", "row_cards")})
    elif step == "gate":
        gate()
