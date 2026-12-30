"""Dynamic reader, the code side (DYNAMIC_RULES.md). No model call here.

  issues    check every page's first read (and read2) against the text layer; write runs/<g>/issues.json
            (the pages the settle call must see: leftover text, quotes not found, disagreeing cells)
  assemble  merge settle replies, check everything again, and write out/<g>.json: the document profile,
            sections, legend, chunks with inherited scope, parameter rows; plus out/stats.json
  gate      the pass marks G1-G5 and the reported numbers (G6, the answer test, is in dyn_eval.py)

usage: dyn_build.py issues|assemble|gate [GUIDE,...|all]
"""

import json
import pathlib
import re
import subprocess
import sys
from collections import Counter

import pypdfium2 as pdfium

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from build import Page, norm, tokens  # noqa: E402  (the pilot's checks: verified / close / not_found / visual)
from reader import text_layer  # noqa: E402

from vocab import ALL_US, state_named, valid_line, valid_state  # noqa: E402

GUIDES = json.loads((HERE / "guides.json").read_text())
RUNS, OUT = HERE / "runs", HERE / "out"
OK = ("verified", "close")
FOOTER = re.compile(r"in arizona, california, new hampshire, texas,? and washington|by hartford fire insurance company", re.I)


def rec(path: pathlib.Path) -> dict:
    if not path.exists():
        return {}
    r = json.loads(path.read_text())
    return r.get("parsed") or {} if r.get("ok") else {}


def pages_of(guide: str) -> list[str]:
    d = pdfium.PdfDocument(str(HERE / f"pdfs/{guide}.pdf"))
    return [text_layer(d, i) for i in range(len(d))]


# ---------- the document's own legend, used to place a mark cell on the shared scale ----------
def _fold(ws: list[str]) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in ws]


def scale_of(cell: str, legend: list[dict]) -> str | None:
    """Join a mark cell to the document's own legend (both are the model's readings). A cell that is exactly a
    printed mark ("NA") takes that entry. Else the cell's meaning (the words after "mark:" when the reader wrote
    one) is compared with each printed meaning: the longest run of words they share from the start wins
    ("Target class" -> "Target classes with minimal ..."); with none, the most words shared; with no meaning words
    at all, the best overlap with an entry's mark. A tie between entries on different scales gives None."""
    n = norm(cell)
    if not n:
        return None
    exact = {e.get("scale") for e in legend if norm(e.get("mark") or "") == n}
    if exact:
        return exact.pop() if len(exact) == 1 else None
    meaning = cell.split(":", 1)[1] if ":" in cell else cell
    cm = _fold(tokens(meaning))
    hits = []
    for e in legend:
        lm = _fold(tokens(e.get("meaning") or ""))
        run = 0
        for x, y in zip(cm, lm):
            if x != y:
                break
            run += 1
        if not run:  # the meaning may follow a mark word the cell repeats ("green Target"): any shared start
            run = max((k for k in range(1, len(lm) + 1) if " ".join(lm[:k]) in " ".join(cm)), default=0)
        if run:
            hits.append((run, e.get("scale")))
    if not hits:
        cw = Counter(_fold(tokens(meaning)))
        for e in legend:
            ov = sum((cw & Counter(_fold(tokens(e.get("meaning") or "")))).values())
            if ov:
                hits.append((ov / 100, e.get("scale")))  # weaker than any shared start
    if not hits:
        cw = set(tokens(cell))
        for e in legend:
            mk = set(tokens(e.get("mark") or ""))
            if mk and len(mk & cw) / len(mk) >= 0.5:
                hits.append((len(mk & cw) / len(mk) / 1000, e.get("scale")))
    if not hits:
        return None
    hits.sort(key=lambda x: -x[0])
    top = {sc for v, sc in hits if v == hits[0][0]}
    return top.pop() if len(top) == 1 else None


def legend_of(guide: str) -> list[dict]:
    return [e for e in rec(RUNS / guide / "survey.json").get("legend") or [] if isinstance(e, dict)]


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
        kept = {"states": [], "excluded": [], "lines": []}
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
    page_toks = page.toks - running
    covered = sum(min(n, got[w]) for w, n in page_toks.items())
    total = sum(page_toks.values())
    left = []
    for line in text.splitlines():
        lt = Counter(tokens(line))
        n = sum(lt.values())
        if n >= 3 and sum(min(c, got[w] + running[w]) for w, c in lt.items()) / n < 0.5:
            left.append(line.strip())
    return {"res": res, "covered": covered, "total": total, "leftover": left, "failed": failed, "visual_page": page.words < 5}


def mark_cols(rows: list[list[str]]) -> set[int]:
    """Columns after the first whose values repeat (few distinct values over many rows): the mark columns. The
    rest (class, segment, code) identify the row. Structure only: no word in a cell decides it."""
    out = set()
    width = max((len(r) for r in rows), default=0)
    for k in range(1, width):
        vals = [norm(r[k]) for r in rows if k < len(r) and r[k].strip()]
        if len(vals) >= 3 and len(set(vals)) <= max(3, len(vals) // 2):
            out.add(k)
    return out


def row_key(cells: list[str], marks: set[int]) -> tuple:
    return tuple(norm(x) for k, x in enumerate(cells) if k not in marks)


def tables(p: dict) -> list[dict]:
    return [b for b in p.get("blocks") or [] if isinstance(b, dict) and b.get("kind") == "table" and b.get("has_marks")]


def disagreements(p1: dict, p2: dict, legend: list[dict]) -> list[tuple]:
    """Cells two independent reads give differently: tables matched in order, rows by their identifying cells
    (every non-mark column), mark columns compared on the shared scale when both cells can be placed on it."""
    out = []
    for t1, t2 in zip(tables(p1), tables(p2)):
        r1 = [[str(x) for x in (r.get("cells") or [])] for r in (t1.get("table") or {}).get("rows") or [] if isinstance(r, dict)]
        r2 = [[str(x) for x in (r.get("cells") or [])] for r in (t2.get("table") or {}).get("rows") or [] if isinstance(r, dict)]
        m1 = mark_cols(r1)
        rows2 = {row_key(c, mark_cols(r2)): c for c in r2}
        for ri, c1 in enumerate(r1):
            c2 = rows2.get(row_key(c1, m1))
            if not c2:
                continue
            for ci in sorted(m1):
                if ci >= len(c1) or ci >= len(c2):
                    continue
                a, b = c1[ci], c2[ci]
                sa, sb = scale_of(a, legend), scale_of(b, legend)
                if sa and sb:
                    same = sa == sb
                elif sa or sb:
                    same = False  # one read placed it, the other could not: the image decides
                else:
                    same = not (a.strip() or b.strip())  # neither read could place it: the image decides
                if not same:
                    out.append((t1.get("id"), ri, ci, a, b))
    return out


def issues(guide: str) -> dict:
    texts, legend, out = pages_of(guide), legend_of(guide), {}
    for i, text in enumerate(texts):
        p = rec(RUNS / guide / f"p{i + 1:03d}.json")
        if not p:
            continue
        c = page_check(text, p)
        p2 = rec(RUNS / guide / f"p{i + 1:03d}.read2.json")
        dis = disagreements(p, p2, legend) if p2 else []
        left_toks = sum(len(tokens(x)) for x in c["leftover"])
        if (c["leftover"] and left_toks >= 5) or c["failed"] or dis:
            out[str(i + 1)] = {"leftover": c["leftover"], "failed": c["failed"], "disagree": dis}
    (RUNS / guide / "issues.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


# ---------- merge the settle reply into the first read ----------
def merged(guide: str, i: int) -> tuple[dict, dict]:
    p = json.loads(json.dumps(rec(RUNS / guide / f"p{i + 1:03d}.json")))
    s = rec(RUNS / guide / f"p{i + 1:03d}.settle.json")
    info = Counter()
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


# ---------- assemble ----------
def find_quote(q: str, texts: list[str], page: int | None) -> tuple[str, int | None]:
    """A profile quote is checked on the page it names, else on any page."""
    if not q:
        return "missing", None
    order = ([page - 1] if page and 0 < page <= len(texts) else []) + list(range(len(texts)))
    best = "not_found"
    for i in order:
        ck = Page(texts[i]).check(q)
        if ck in OK:
            return ck, i + 1
        if ck == "visual":
            best = "visual"
    return best, None


def profile(s: dict, texts: list[str]) -> dict:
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
    terr = {"applies_in": [], "excluded": []}
    t = s.get("territory") or {}
    for key in terr:
        for x in t.get(key) or [] if isinstance(t, dict) else []:
            if not isinstance(x, dict):
                continue
            code, q = x.get("code"), x.get("quote") or ""
            ck, pg = find_quote(q, texts, x.get("page"))
            if ck in OK and valid_state(code) and state_named(code, q):
                terr[key].append({"code": code, "printed": x.get("printed"), "quote": q, "page": pg})
            else:
                dropped.append((f"territory.{key}", code, ck if ck not in OK else "quote does not name it" if valid_state(code) else "not a code"))
    prof["territory"] = terr
    prof["not_territory"] = [x for x in s.get("not_territory") or [] if isinstance(x, dict)]
    prof["what_it_is"] = s.get("what_it_is")
    prof["dropped"] = dropped
    return prof


def section_scopes(s: dict, texts: list[str]) -> list[dict]:
    out = []
    for x in s.get("sections") or []:
        if not isinstance(x, dict) or not x.get("heading"):
            continue
        page = Page(texts[x["page"] - 1]) if isinstance(x.get("page"), int) and 0 < x["page"] <= len(texts) else None
        sc = {"states": [], "excluded": [], "lines": []}
        for key in sc:
            for y in x.get(key) or []:
                if not isinstance(y, dict) or not page:
                    continue
                code, q = y.get("code"), y.get("quote") or ""
                good = page.check(q) in OK and (valid_line(code) if key == "lines" else valid_state(code) and state_named(code, q))
                if good:
                    sc[key].append({"code": code, "quote": q})
        out.append({"heading": x["heading"], "page": x.get("page"), **sc})
    return out


def resolve(own: dict, sec: dict | None, prof: dict) -> dict:
    """Scope for one chunk or value: its own words, then its section, then the document, else not stated."""
    st = {"states": [], "excluded": [], "state_source": "not_stated", "state_quotes": [], "lines": [], "line_source": "not_stated"}
    for src, sc in (("own", own), ("section", sec or {}), ("document", {"states": prof["territory"]["applies_in"], "excluded": prof["territory"]["excluded"]})):
        if sc.get("states") or sc.get("excluded"):
            st.update(states=[x["code"] for x in sc.get("states", [])], excluded=[x["code"] for x in sc.get("excluded", [])], state_source=src,
                      state_quotes=sorted({x["quote"] for x in sc.get("states", []) + sc.get("excluded", [])}))
            break
    if own.get("lines"):
        st.update(lines=sorted({x["code"] for x in own["lines"]}), line_source="own")
    elif sec and sec.get("lines"):
        st.update(lines=sorted({x["code"] for x in sec["lines"]}), line_source="section")
    elif len({x["code"] for x in prof["lines"]}) == 1:
        st.update(lines=[prof["lines"][0]["code"]], line_source="document")
    return st


def assemble(guide: str) -> dict:
    meta, texts = GUIDES[guide], pages_of(guide)
    s, legend = rec(RUNS / guide / "survey.json"), legend_of(guide)
    prof, secs = profile(s, texts), section_scopes(s, texts)
    title = prof["title"]["value"] if prof["title"]["value"] != "not stated" else guide
    sec_by_head = {}
    for x in secs:
        sec_by_head.setdefault((x["page"], norm(x["heading"])), x)
    chunks, params, stats = [], [], Counter()
    stack, current = [], None
    for i, text in enumerate(texts):
        p, info = merged(guide, i)
        stats.update(info)
        if not p:
            stats["pages_unread"] += 1
            continue
        c = page_check(text, p)
        stats["words_total"] += c["total"]
        stats["words_covered"] += c["covered"]
        res = c["res"]
        bmap = {}
        for b in p.get("blocks") or []:
            if not isinstance(b, dict):
                continue
            bid, kind = str(b.get("id")), b.get("kind")
            r = res["blocks"].get(bid, {})
            own = r.get("scope") or {}
            if kind == "heading":
                lvl = int(b.get("level") or 1) if str(b.get("level") or "1").isdigit() else 1
                stack = [x for x in stack if x[0] < lvl] + [(lvl, b.get("text") or "")]
                hit = sec_by_head.get((i + 1, norm(b.get("text") or "")))
                if hit:
                    current = hit
                continue
            path = [x[1] for x in stack if norm(x[1]) != norm(title)]
            head = f"{meta['carrier']} — {title}" + (f" › {' › '.join(path[-2:])}" if path else "")
            scope = resolve(own, current, prof)
            bmap[bid] = (scope, path, head)
            base = {"guide": guide, "carrier": meta["carrier"], "page": i + 1, "section_path": path, **scope,
                    "about": b.get("about"), "visual_only": c["visual_page"]}
            if kind == "table":
                t = b.get("table") or {}
                cols = [str(x) for x in t.get("columns") or []]
                all_rows = [[str(x) for x in (r.get("cells") or [])] for r in t.get("rows") or [] if isinstance(r, dict)]
                mcols = mark_cols(all_rows) if b.get("has_marks") else set()
                group = None
                for ri, row in enumerate(t.get("rows") or []):
                    cells = [str(x) for x in (row.get("cells") or [])] if isinstance(row, dict) else []
                    filled = [x for x in cells if x.strip()]
                    if len(filled) == 1 and cells and cells[0].strip():
                        group = cells[0]
                        continue
                    if not filled:
                        continue
                    parts, marks = [], []
                    for k, x in enumerate(cells):
                        if not x.strip():
                            continue
                        name = cols[k] if k < len(cols) else ""
                        parts.append(f"{name}: {x}" if name else x)
                        if k in mcols:
                            marks.append({"col": name, "cell": x, "scale": scale_of(x, legend) or "not_settled"})
                    ctx = head + (f" › {t.get('title')}" if t.get("title") else "") + (f" › {group}" if group else "")
                    chunks.append({**base, "ref": f"{guide}:p{i + 1}.{bid}.r{ri + 1}", "kind": "table_row", "row_label": " | ".join(x for k, x in enumerate(cells) if k not in mcols and x.strip()),
                                   "row_cells": [x for k, x in enumerate(cells) if k not in mcols and x.strip()],
                                   "marks": marks, "text": f"{ctx}\n" + " | ".join(parts)})
                    stats["chunks_table_row"] += 1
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
                   "lines": [{"code": x, "quote": q} for x in v.get("lines") or [] if valid_line(x)]}
            bscope, path, head = bmap.get(str(v.get("block")), (None, [], f"{meta['carrier']} — {title}"))
            if own["states"] or own["excluded"] or own["lines"]:
                scope = resolve(own, current, prof)
            elif bscope:
                scope = bscope
            else:
                scope = resolve({}, current, prof)
            card = [f"{v.get('parameter')}: {v.get('value')}"]
            if v.get("applies_to"):
                card.append(f"Applies to: {v['applies_to']}")
            if scope["lines"]:
                card.append(f"Line: {', '.join(scope['lines'])}")
            if scope["states"] or scope["excluded"]:
                card.append(f"Where: {', '.join(scope['states']) or '-'}" + (f"; not in {', '.join(scope['excluded'])}" if scope["excluded"] else ""))
            card.append(f'Printed: "{q}"')
            params.append({"guide": guide, "carrier": meta["carrier"], "page": i + 1, "ref": f"{guide}:p{i + 1}.v{k}",
                           "parameter": v.get("parameter"), "value": v.get("value"), "number": v.get("number"),
                           "number_max": v.get("number_max"), "unit": v.get("unit"), "operator": v.get("operator"),
                           "applies_to": v.get("applies_to"), "quote": q, "check": ck, "added_by": v.get("added_by"),
                           "section_path": path, **scope, "text": f"{head}\n" + "\n".join(card)})
            stats["params"] += 1
    stats["coverage_pct"] = round(100 * stats["words_covered"] / max(stats["words_total"], 1), 1)
    OUT.mkdir(exist_ok=True)
    doc = {"guide": guide, "carrier": meta["carrier"], "profile": prof, "sections": secs, "legend": legend,
           "parameters_named": s.get("parameters") or [], "chunks": chunks, "params": params, "stats": dict(stats)}
    (OUT / f"{guide}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return doc


# ---------- gate ----------
def grid(doc: dict, cols: dict) -> dict:
    out = {}
    for ch in doc["chunks"]:
        for m in ch.get("marks") or []:
            lob = cols.get(m["col"].strip())
            if lob:
                for lab in ch.get("row_cells") or [ch["row_label"]]:
                    out[(norm(lab), lob)] = (m["scale"], m["cell"])
    return out


def score(doc: dict, truth_file: str, cols: dict, old_fn) -> dict:
    to_scale = {"target": "writes", "acceptable": "writes", "restricted": "refers", "declined": "does_not_write"}
    truth = {}
    for l in open(HERE.parent / truth_file):
        parts = l.rstrip("\n").split("|")
        truth[(norm(parts[-3]), parts[-2])] = parts[-1]
    g, c, wrong = grid(doc, cols), Counter(), []
    for key, want in truth.items():
        if key not in g:
            c["not_found"] += 1
            continue
        got, cell = g[key]
        if got == "not_settled":
            c["unsettled"] += 1
        elif got == to_scale[want]:
            c["right"] += 1
        else:
            c["wrong"] += 1
            wrong.append((key, cell, got, want))
        o = old_fn(cell)
        c["old_right" if o == want else "old_unreadable" if o is None else "old_wrong"] += 1
    return {"counts": dict(c), "truth_cells": len(truth), "wrong_examples": wrong[:10]}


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
    # G1: every stored item's quote is on its page (text-layer pages); visual-only items counted apart
    g1 = Counter()
    for d in docs.values():
        for ch in d["chunks"]:
            if ch["kind"] != "table_row":
                g1["visual_only" if ch.get("visual_only") else "ok" if ch.get("check") in OK else "BAD"] += 1
        for v in d["params"]:
            g1["visual_only" if v["check"] == "visual" else "ok" if v["check"] in OK else "BAD"] += 1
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
        for x in d["profile"]["territory"]["applies_in"] + d["profile"]["territory"]["excluded"]:
            if FOOTER.search(x["quote"]):
                bad.append((g, "document", x["code"]))
        for x in d["sections"]:
            for y in x["states"] + x["excluded"]:
                if FOOTER.search(y["quote"]):
                    bad.append((g, f"section {x['heading']}", y["code"]))
        for item in d["chunks"] + d["params"]:
            if any(FOOTER.search(q) for q in item.get("state_quotes") or []):
                bad.append((g, item["ref"], item["states"] + item["excluded"]))
    report["G4"] = {"pass": not bad, "footer_states": bad}
    # G5: document territory, for the hand check
    report["G5_for_hand_check"] = {g: {"applies_in": [(x["code"], x["quote"]) for x in d["profile"]["territory"]["applies_in"]],
                                       "excluded": [(x["code"], x["quote"]) for x in d["profile"]["territory"]["excluded"]],
                                       "dropped": [x for x in d["profile"]["dropped"] if x[0].startswith("territory")]} for g, d in docs.items()}
    # reported: scope and lines, dev today vs new
    dev = dev_numbers()
    rows = {}
    for g, d in docs.items():
        n = len(d["chunks"]) or 1
        rows[g] = {"dev_chunks": dev[g].get("n"), "dev_stated_pct": round(100 * (dev[g].get("stated") or 0) / max(dev[g].get("n") or 1, 1), 1),
                   "dev_with_line": dev[g].get("with_line"), "new_chunks": len(d["chunks"]),
                   "new_stated_pct": round(100 * sum(1 for c in d["chunks"] if c["state_source"] != "not_stated") / n, 1),
                   "new_state_source": dict(Counter(c["state_source"] for c in d["chunks"])),
                   "new_with_line_pct": round(100 * sum(1 for c in d["chunks"] if c["lines"]) / n, 1),
                   "params": len(d["params"]), "parameters_named": len(d["parameters_named"]),
                   "settle": {k: d["stats"].get(k, 0) for k in ("blocks_added", "values_added", "quotes_fixed", "cells_decided", "unsettled")}}
    report["by_guide"] = rows
    (OUT / "gate.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    for k in ("G1", "G2", "G3", "G4"):
        print(k, "PASS" if report[k]["pass"] else "FAIL", json.dumps({x: y for x, y in report[k].items() if x != "pass"}, default=str)[:600])
    print("G5 (hand check):")
    for g, v in report["G5_for_hand_check"].items():
        print(f"  {g}: applies {v['applies_in']} excluded {v['excluded']} dropped {v['dropped']}")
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
            print(g, {k: d["stats"].get(k) for k in ("coverage_pct", "chunks_text", "chunks_table_row", "params")})
    elif step == "gate":
        gate()
