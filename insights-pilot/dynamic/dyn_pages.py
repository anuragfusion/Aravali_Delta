"""Page-to-chunks view (Showcase 1, item 2): one page of a guide shown as the items stored from it, in page order,
each with its states and lines and where they came from: its own words, its section heading, its grid's columns,
the whole guide, or not stated (the order resolve() in dyn_build.py follows). Rendering only: no model call, no
network, nothing about any one carrier. Writes out_<tag>/pages.md.

    DYN_TAG=v11 ../.venv/bin/python dyn_pages.py                  # per guide, the page with the most kinds of source
    DYN_TAG=v11 ../.venv/bin/python dyn_pages.py amtrust_bop:3    # the pages named
"""

import json
import re
import sys
from collections import Counter

from dyn_cards import NS, cell, quoted
from paths import HERE, OUT, TAG

FROM = {"own": "its own words", "section": "its section heading", "document": "the whole guide",
        "columns": "its grid's columns", "columns_and_marks": "its grid's columns + its cells", "not_stated": "not stated"}
FLAGS = {"close": "quote close, not exact", "visual": "marks only, not on the text layer"}
WIDTH = 150


def short(s: str, n: int = WIDTH) -> str:
    s = " ".join(str(s).split())
    return cell(s if len(s) <= n else s[: n - 1] + "…")


def body(text: str) -> str:
    """The item's own text: the stored text less its first line, which is the context (carrier — title › path)."""
    return text.split("\n", 1)[1] if "\n" in text else text


def items_on(d: dict, page: int) -> list[dict]:
    return [x for x in d["chunks"] + d["params"] if x.get("page") == page]


def kinds_of_source(xs: list[dict]) -> int:
    return len({x.get("state_source") for x in xs} | {f"l:{x.get('line_source')}" for x in xs}
               | {"lim" for x in xs if x.get("limited")} | {"exc" for x in xs if x.get("excluded")})


def names_own_territory(xs: list[dict]) -> bool:
    return any("own" in (x.get("state_source"), x.get("limited_source")) for x in xs)


def pick_page(d: dict) -> int:
    """A page where a passage names its own territory if there is one, then the most kinds of source (states and
    lines), then the page nearest 25 items (readable, not empty), then the earlier page."""
    pages = sorted({x["page"] for x in d["chunks"] + d["params"]})
    return min(pages, key=lambda p: (not names_own_territory(items_on(d, p)), -kinds_of_source(items_on(d, p)),
                                     abs(len(items_on(d, p)) - 25), p))


def order(ref: str) -> tuple:
    """Page order from a ref: blocks bN (sN added on the second look go after), rows rN, a row's marks card after it."""
    tail = ref.split(":", 1)[1].split(".")[1:]
    key = []
    for t in tail:
        m = re.fullmatch(r"([a-z]+)(\d+)", t)
        key.append(({"b": 0, "s": 1, "r": 0, "v": 9}.get(m.group(1), 5), int(m.group(2))) if m else (8, 0))
    return tuple(key)


def states(x: dict) -> tuple[str, str]:
    """Where it applies or is excluded, and a limit noted apart (it never stops the search for where it applies);
    each with its source, and the quote when the item's own words say it."""
    parts, srcs = [], []
    quotes = " ".join(quoted(q, None) for q in x.get("state_quotes") or [])
    if x.get("states") or x.get("excluded"):
        parts.append("; ".join(filter(None, [", ".join(x.get("states") or []),
                                             "excluded " + ", ".join(x["excluded"]) if x.get("excluded") else ""])))
        srcs.append(FROM.get(x["state_source"], x["state_source"]) + (f" {quotes}" if x["state_source"] == "own" else ""))
    if x.get("limited"):
        ls = x.get("limited_source") or x.get("state_source")
        parts.append("limited " + ", ".join(x["limited"]))
        srcs.append("limited: " + FROM.get(ls, ls) + (f" {quotes}" if ls == "own" else ""))
    return "; ".join(parts) or "–", "; ".join(srcs) or FROM["not_stated"]


def lines(x: dict) -> tuple[str, str]:
    return ", ".join(x.get("lines") or []) or "–", FROM.get(x.get("line_source"), x.get("line_source"))


def label(x: dict) -> str:
    ref = x["ref"].split(":", 1)[1].split(".", 1)[1]
    kind = {"row_card": "marks card", "value": "statement"}.get(x["kind"], x["kind"].replace("_", " "))
    flags = [FLAGS[x["check"]]] if x.get("check") in FLAGS else []
    flags += ["added on the second look"] if x.get("added_by") else []
    flags += ["visual only"] if x.get("visual_only") else []
    return f"`{ref}` {kind}" + (f" ({'; '.join(flags)})" if flags else "")


def text_of(x: dict) -> str:
    if x["kind"] == "value":
        return short(f"{x.get('parameter') or ''}: {x.get('value')}" if x.get("parameter") else x.get("value") or "")
    if x["kind"] == "row_card":
        rows = [r for r in body(x["text"]).split("\n")[1:] if r.strip() and not r.startswith("Line")]
        return short("; ".join(rows))
    return short(body(x["text"]))


def row(x: dict, sub: bool = False) -> str:
    (s, ssrc), (ln, lsrc) = states(x), lines(x)
    return f"| {'↳ ' if sub else ''}{label(x)} | {text_of(x)} | {s} | {ssrc} | {ln} | {lsrc} |"


def tree(xs: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Passages and rows in page order, each with its marks card and the statements whose quote is in its text."""
    norm = lambda s: " ".join(str(s).split()).casefold()  # noqa: E731
    top = sorted([x for x in xs if x["kind"] not in ("value", "row_card")], key=lambda x: order(x["ref"]))
    out = [(x, []) for x in top]
    by_ref = {x["ref"]: kids for x, kids in out}
    loose = []
    for x in sorted([x for x in xs if x["kind"] in ("value", "row_card")], key=lambda x: order(x["ref"])):
        if x["kind"] == "row_card" and x["ref"].removesuffix(".card") in by_ref:
            by_ref[x["ref"].removesuffix(".card")].append(x)
            continue
        q = norm(x.get("quote") or "")
        home = next((kids for p, kids in out if q and q in norm(body(p["text"]))), None)
        if home is None and q:  # a quote that runs across a row's cells: the one row holding all its words
            words = set(q.split())
            rows = [kids for p, kids in out if p["kind"] == "table_row" and words <= set(norm(body(p["text"]).replace("|", " ")).split())]
            home = rows[0] if len(rows) == 1 else None
        (home if home is not None else loose).append(x)
    return out + [(x, []) for x in loose]


def header(d: dict, page: int, picked: bool) -> list[str]:
    p, t, xs = d["profile"], d["profile"]["territory"], items_on(d, page)
    kinds = Counter({"value": "statements", "row_card": "marks cards", "table_row": "grid rows"}.get(x["kind"], "passages")
                    for x in xs)
    md = [f"## {cell(d['carrier'])}: `{d['guide']}`, page {page}",
          f"{len(xs)} stored items: " + ", ".join(f"{n} {k}" for k, n in kinds.most_common())
          + (" · picked by the rule above" if picked else ""), ""]
    terr = [f"{name} `{x.get('code')}` {quoted(x.get('quote'), x.get('page'))}"
            for k, name in (("applies_in", "applies"), ("excluded", "excluded"), ("limited", "limited")) for x in t.get(k, [])]
    md.append("**What the whole guide passes down**")
    md.append(f"- Territory: {'; '.join(terr) or NS + ' (so nothing is passed down)'}")
    dl = sorted({x.get("code") for x in p.get("lines", []) if x.get("code")})
    md.append(f"- Lines: {', '.join(dl) or NS}" + (" (one line, so it is passed down)" if len(dl) == 1 else
                                                    " (more than one line, so none is passed down)" if dl else ""))
    secs = [s for s in d.get("sections", []) if s.get("page") == page and any(s.get(k) for k in ("states", "excluded", "limited", "lines"))]
    for s in secs:
        got = [f"lines {', '.join(f'`{c.get('code')}` {quoted(c.get('quote'), None)}' if isinstance(c, dict) else c for c in s['lines'])}"] if s.get("lines") else []
        got += [f"{k} {', '.join(c.get('code') if isinstance(c, dict) else c for c in s[k])}" for k in ("states", "excluded", "limited") if s.get(k)]
        md.append(f"- Section “{cell(s['heading'])}” on this page passes down: {'; '.join(got)}")
    if any(x.get("line_source", "").startswith("columns") for x in xs) and p.get("column_lines"):
        md.append("- Grid columns read as lines: " + ", ".join(f"“{cell(k)}” → {', '.join(v)}" for k, v in p["column_lines"].items()))
    ss = Counter(FROM.get(x.get("state_source"), x.get("state_source")) for x in xs)
    ls = Counter(FROM.get(x.get("line_source"), x.get("line_source")) for x in xs)
    md += ["", "**On this page** states from: " + ", ".join(f"{k} {n}" for k, n in ss.most_common())
           + " · lines from: " + ", ".join(f"{k} {n}" for k, n in ls.most_common()), ""]
    return md


def page_view(d: dict, page: int, picked: bool) -> list[str]:
    md = header(d, page, picked)
    path = None
    for x, kids in tree(items_on(d, page)):
        here = " › ".join(x.get("section_path") or []) or "(no heading above it)"
        if here != path:
            md += ["", f"**› {cell(here)}**", "", "| Stored item | Text on the page | States | from | Lines | from |",
                   "|---|---|---|---|---|---|"]
            path = here
        md.append(row(x))
        md += [row(k, sub=True) for k in kids]
    return md + ["", "---", ""]


def main() -> None:
    guides = list(json.loads((HERE / "guides.json").read_text()))
    asked = [a.split(":") for a in sys.argv[1:]]
    pairs = [(g, int(p), False) for g, p in asked] if asked else None
    docs = {g: json.loads((OUT / f"{g}.json").read_text()) for g in ([g for g, _, _ in pairs] if pairs else guides)}
    pairs = pairs or [(g, pick_page(d), True) for g, d in docs.items()]
    md = [f"# One page, as stored ({TAG}): each item with its states and lines and where they came from", "",
          "Each page below is shown as the items stored from it, in page order: passages, grid rows (with the marks "
          "card made from each row) and the statements read from them (shown under the passage that holds their "
          "quote). An item takes its states from its own words first, then its section heading, then the whole "
          "guide; otherwise they are *not stated*. Its lines come from its own words, its section heading, its "
          "grid's columns, or the whole guide when the guide names exactly one line. Text is cut at "
          f"{WIDTH} characters.", "",
          "Which page: per guide, a page where a passage names its own territory if there is one, then the page with "
          "the most kinds of source, then the page nearest 25 items. Name pages to see others: "
          "`dyn_pages.py <guide>:<page>`.", "",
          "| Guide | Page | Items | States from | Lines from |", "|---|---|---|---|---|"]
    for g, p, _ in pairs:
        xs = items_on(docs[g], p)
        cnt = lambda k: ", ".join(f"{FROM.get(s, s)} {n}" for s, n in Counter(x.get(k) for x in xs).most_common())  # noqa: E731
        md.append(f"| `{g}` | {p} | {len(xs)} | {cnt('state_source')} | {cnt('line_source')} |")
    md += ["", "---", ""]
    for g, p, picked in pairs:
        md += page_view(docs[g], p, picked)
    name = "pages.md" if not asked else "pages_" + "_".join(f"{g}-{p}" for g, p, _ in pairs) + ".md"
    (OUT / name).write_text("\n".join(md))
    print(f"wrote {OUT / name}: {len(pairs)} pages, {len(md)} lines")


if __name__ == "__main__":
    main()
