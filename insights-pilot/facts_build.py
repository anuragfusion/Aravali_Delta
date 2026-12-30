"""Facts test, step 1 (code only): the facts store for a reader (FACTS_RULES.md).
Reader facts whose quote is on the page, plus one appetite card per grid row with a cell mapped to the key.
writes facts/<model>.jsonl
usage: facts_build.py MODEL
"""

import json
import sys

from build import is_mark, meaning
from reader import GUIDES, ROOT


def card(meta: dict, title: str, sec: list[str], f: dict) -> str:
    head = f"{meta['carrier']} — {title}" + (f" › {' › '.join(sec)}" if sec else "")
    amt = ""
    if f.get("amount") is not None:
        amt = f"{f.get('operator') or ''} {f['amount']}" + (f"-{f['amount_max']}" if f.get("amount_max") is not None else "") + f" {f.get('unit') or ''}"
    parts = [f"[{f.get('type')}] {f.get('statement') or ''}"]
    for k, v in (("About", f.get("subject")), ("Line", f.get("line")), ("Territory", f.get("territory")), ("Level", f.get("level")), ("Amount", amt.strip())):
        if v:
            parts.append(f"{k}: {v}")
    parts.append(f'Printed: "{f.get("quote")}"')
    return head + "\n" + "\n".join(parts)


def build(model: str) -> None:
    out = []
    for guide, meta in GUIDES.items():
        doc = json.loads((ROOT / f"insights/{model}/{guide}.json").read_text())
        title = (doc.get("profile") or {}).get("title") or guide
        legend = doc.get("legend") or []
        for pg in doc["pages"]:
            blocks = {b.get("id"): b for b in pg["blocks"]}
            for k, f in enumerate(pg.get("facts", [])):
                if f.get("check") == "not_found":
                    continue
                sec = (blocks.get(f.get("block")) or {}).get("section_path") or []
                out.append({"ref": f"{guide}:fact:p{pg['page']}:{k + 1}", "guide": guide, "page": pg["page"], "source": "reader",
                            "type": f.get("type"), "carrier": meta["carrier"], "text": card(meta, title, sec, f)})
            for b in pg["blocks"]:
                if b.get("kind") != "table":
                    continue
                t = b["table"]
                cols = t.get("columns") or []
                tleg = legend + [{"mark": e.get("symbol"), "meaning": e.get("meaning")} for e in t.get("legend") or [] if isinstance(e, dict)]
                group = None
                for r_i, row in enumerate(t.get("rows", [])):
                    cells = [str(x) for x in row.get("cells", [])]
                    filled = [x for x in cells if x.strip()]
                    if len(filled) == 1 and cells and cells[0].strip():
                        group = cells[0]
                        continue
                    about, levels = [], []
                    for c_i, x in enumerate(cells):
                        if not x.strip():
                            continue
                        name = (cols[c_i] if c_i < len(cols) else "").strip()
                        mean = meaning(x, tleg) if is_mark(x) or len(x) <= 4 else None
                        if mean:
                            levels.append(f"{name or 'column ' + str(c_i + 1)}: {mean}")
                        elif not is_mark(x):
                            about.append(f"{name}: {x}" if name else x)
                    if not levels:
                        continue
                    sec = (b.get("section_path") or []) + ([group] if group else [])
                    subj = "; ".join(about)
                    text = (f"{meta['carrier']} — {title}" + (f" › {' › '.join(sec)}" if sec else "") +
                            f"\n[appetite by line] {subj}\n" + "\n".join(levels) + f'\nPrinted row: "{" | ".join(cells)}"')
                    out.append({"ref": f"{guide}:row:p{pg['page']}:{b.get('id')}:{r_i + 1}", "guide": guide, "page": pg["page"],
                                "source": "table", "type": "appetite", "carrier": meta["carrier"], "text": text})
    (ROOT / "facts").mkdir(exist_ok=True)
    (ROOT / f"facts/{model}.jsonl").write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in out))
    by = {}
    for o in out:
        by.setdefault(o["guide"], {}).setdefault(o["source"], 0)
        by[o["guide"]][o["source"]] += 1
    print(model, "cards", len(out), by)


if __name__ == "__main__":
    build(sys.argv[1])
