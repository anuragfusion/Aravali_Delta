"""Penn National grid: each reader's cell meanings against dev's audited class levels (3,470 rows for
GL, BOP, Auto, WC; Prop has no rows). Mapping fixed by the owner's 2026-12-16 rulings: green = target,
orange/amber = restricted, red = declined, NA = declined (not available for that line).

usage: penn_check.py MODEL[,MODEL]
"""

import json
import sys
from collections import Counter

from build import features, norm

LINES = {"GL": "GL", "BOP": "BOP", "Auto": "AUTO", "WC": "WC"}


def level(cell: str) -> str | None:
    c = norm(cell)
    if c.startswith("na") or "not available" in c:
        return "declined"
    # a cell may carry the key's meaning instead of the colour, on pages that print the key
    if "not a desirable" in c:
        return "declined"
    if "additional underwriting" in c:
        return "restricted"
    if "target" in c:
        return "target"
    _, colour = features(cell)
    if colour == {"green"}:
        return "target"
    if colour & {"orange", "yellow"} and len(colour) == 1:
        return "restricted"
    if colour == {"red"}:
        return "declined"
    return None


def main(model: str) -> None:
    truth = {}
    for line in open("penn_truth.psv"):
        _, label, lob, app = line.rstrip("\n").split("|")
        truth[(norm(label), lob)] = app
    doc = json.load(open(f"insights/{model}/penn_national.json"))
    c, wrong = Counter(), []
    seen = set()
    for p in doc["pages"]:
        for b in p["blocks"]:
            if b.get("kind") != "table":
                continue
            cols = b["table"].get("columns") or []
            for row in b["table"].get("rows", []):
                cells = row.get("cells", [])
                if not cells:
                    continue
                label = norm(cells[0])
                for k, col in enumerate(cols):
                    lob = LINES.get(col.strip())
                    if not lob or k >= len(cells) or (label, lob) not in truth:
                        continue
                    seen.add((label, lob))
                    got, want = level(cells[k]), truth[(label, lob)]
                    c["right" if got == want else "unreadable" if got is None else "wrong"] += 1
                    if got and got != want:
                        wrong.append((p["page"], cells[0], col, cells[k], want))
    c["missing"] = len(truth) - len(seen)
    n = c["right"] + c["wrong"] + c["unreadable"]
    print(f"{model}: cells compared {n} of {len(truth)}: right {c['right']} ({100 * c['right'] / max(n, 1):.1f}%), wrong {c['wrong']}, "
          f"unreadable {c['unreadable']}, rows not found {c['missing']}")
    for w in wrong[:8]:
        print("   wrong:", w)


if __name__ == "__main__":
    for m in sys.argv[1].split(","):
        main(m)
