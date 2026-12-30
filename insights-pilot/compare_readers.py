"""Haiku 5.5 vs Sonnet 5.5 reading test: same pages, prompt and images; same code checks.
- Penn National grid vs dev's audited levels (penn_truth.psv)
- AmTrust grid vs dev's AmTrust rows (amtrust_truth.psv; built by the chunker, not hand-audited)
- cell-by-cell agreement between the two readers on every grid
- completeness, quote checks, facts, cost (gateway and list-price estimate), time
usage: compare_readers.py sonnet,haiku
"""

import json
import statistics
import sys
from collections import Counter

from build import features, is_mark, meaning, norm
from penn_check import level as penn_level
from reader import GUIDES, ROOT

LIST_PRICE = {"sonnet": (2.0, 10.0), "haiku": (0.10, 0.50), "qwen": (None, None)}  # Anthropic list $/MTok; Bedrock may differ


def amtrust_level(cell: str) -> str | None:
    c = norm(cell)
    if "ineligible" in c or "not available" in c:
        return "declined"
    if "preferred" in c:
        return "target"
    if "eligible" in c:
        return "acceptable"
    _, col = features(cell)
    return {frozenset({"green"}): "target", frozenset({"yellow"}): "acceptable", frozenset({"red"}): "declined"}.get(frozenset(col))


def grid_cells(model: str, guide: str):
    """(page, row label, column, cell text, meaning) for every mark cell of every table."""
    doc = json.loads((ROOT / f"insights/{model}/{guide}.json").read_text())
    legend = doc.get("legend") or []
    for pg in doc["pages"]:
        for b in pg["blocks"]:
            if b.get("kind") != "table":
                continue
            cols = b["table"].get("columns") or []
            tleg = legend + [{"mark": e.get("symbol"), "meaning": e.get("meaning")} for e in b["table"].get("legend") or [] if isinstance(e, dict)]
            for row in b["table"].get("rows", []):
                cells = [str(x) for x in row.get("cells", [])]
                label = next((x for x in cells if x.strip() and not is_mark(x) and len(x) > 4 and not x.strip().isdigit()), "")
                if label == (cells[0] if cells else "") and len(cells) > 1 and cols and cols[0].lower().startswith("segment"):
                    label = cells[1]
                for k, x in enumerate(cells):
                    if k < len(cols) and (is_mark(x) or norm(x) in ("na", "n/a")):
                        yield pg["page"], norm(label), cols[k].strip(), x, meaning(x, tleg)


def score_key(model: str, guide: str, truth_file: str, lines: dict, level_fn) -> Counter:
    truth = {}
    for l in open(ROOT / truth_file):
        parts = l.rstrip("\n").split("|")
        label, lob, app = parts[-3], parts[-2], parts[-1]
        truth[(norm(label), lob)] = app
    c = Counter()
    for _, label, col, cell, mean in grid_cells(model, guide):
        lob = lines.get(col)
        if not lob or (label, lob) not in truth:
            continue
        got = level_fn(f"{cell} {mean or ''}")
        want = truth[(label, lob)]
        c["right" if got == want else "unreadable" if got is None else "wrong"] += 1
    c["key_cells"] = len(truth)
    return c


def unified(cell: str, mean: str | None) -> str | None:
    t = norm(f"{cell} {mean or ''}")
    # "Target classes with minimal or no underwriting referral needed" contains "referral": match target/preferred first
    for words, lvl in ((("not a desirable", "ineligible", "not a market", "not available", "declin"), "no"),
                       (("target", "preferred", "acceptable"), "yes"),
                       (("additional underwriting", "will consider", "eligible", "refer to"), "maybe")):
        if any(w in t for w in words):
            return lvl if not (lvl == "maybe" and "ineligible" in t) else "no"
    if t.startswith("na"):
        return "no"
    _, col = features(cell)
    return {frozenset({"green"}): "yes", frozenset({"yellow"}): "maybe", frozenset({"orange"}): "maybe", frozenset({"red"}): "no"}.get(frozenset(col))


def main() -> None:
    a, b = sys.argv[1].split(",")
    for m in (a, b):
        print(f"\n===== {m}")
        ch = json.loads((ROOT / f"checks/{m}.json").read_text())
        tot = Counter()
        for g, cc in ch.items():
            tot.update({k: v for k, v in cc.items() if k != "completeness_pct"})
        print("completeness %:", {g: cc["completeness_pct"] for g, cc in ch.items()})
        blocks = sum(v for k, v in tot.items() if k.startswith("block_"))
        facts = sum(v for k, v in tot.items() if k.startswith("fact_"))
        print(f"blocks {blocks}: verified {tot['block_verified']} close {tot['block_close']} not_found {tot['block_not_found']} | "
              f"facts {facts}: verified {tot['fact_verified']} close {tot['fact_close']} not_found {tot['fact_not_found']}")
        print("fact types:", {k[9:]: v for k, v in sorted(tot.items()) if k.startswith("facttype_")})
        cost = secs_list = 0
        secs_list, retries, fails, pt, ct = [], 0, 0, 0, 0
        for f in (ROOT / f"runs/{m}").glob("*/p*.json"):
            r = json.loads(f.read_text())
            fails += not r.get("ok")
            retries += len(r["attempts"]) - 1
            for at in r["attempts"]:
                cost += at.get("cost", 0)
                if at.get("secs"):
                    secs_list.append(at["secs"])
                u = at.get("usage") or {}
                pt += u.get("prompt_tokens", 0)
                ct += u.get("completion_tokens", 0)
        pin, pout = LIST_PRICE.get(m, (None, None))
        est = f"${(pt * pin + ct * pout) / 1e6:.2f}" if pin else "n/a"
        print(f"pages failed {fails}, retries {retries}, gateway cost ${cost:.2f}, list-price estimate {est} "
              f"(tokens in {pt:,} out {ct:,}), median secs/page {statistics.median(secs_list):.1f}")
        pc = score_key(m, "penn_national", "penn_truth.psv", {"GL": "GL", "BOP": "BOP", "Auto": "AUTO", "WC": "WC"}, penn_level)
        ac = score_key(m, "amtrust_bop", "amtrust_truth.psv", {"BOP": "BOP", "WC": "WC", "UMB": "UMB", "AUTO": "AUTO", "IM": "IM", "Cyber": "CYBER"}, amtrust_level)
        for name, c in (("Penn National (audited)", pc), ("AmTrust (dev rows)", ac)):
            n = c["right"] + c["wrong"] + c["unreadable"]
            print(f"{name}: compared {n} (key {c['key_cells']}): right {c['right']} ({100 * c['right'] / max(n, 1):.1f}%), wrong {c['wrong']}, unreadable {c['unreadable']}")
    print("\n===== agreement on grid cells (same guide, page, row, column)")
    for g in GUIDES:
        A = {(p, l, col): unified(x, mn) for p, l, col, x, mn in grid_cells(a, g)}
        B = {(p, l, col): unified(x, mn) for p, l, col, x, mn in grid_cells(b, g)}
        both = [k for k in A if k in B]
        if not both:
            continue
        agree = sum(A[k] == B[k] and A[k] is not None for k in both)
        only_a = sum(A[k] is not None and B[k] is None for k in both)
        only_b = sum(B[k] is not None and A[k] is None for k in both)
        diff = sum(A[k] is not None and B[k] is not None and A[k] != B[k] for k in both)
        print(f"{g:16} cells matched {len(both):5}: same level {agree}, different level {diff}, only {a} read {only_a}, only {b} read {only_b}")


if __name__ == "__main__":
    main()
