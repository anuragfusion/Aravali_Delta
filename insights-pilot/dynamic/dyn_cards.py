"""Document cards (Showcase 1, item 1): one card per guide from a run's assembled outputs (out_<tag>/<guide>.json),
every field with the quote and page it was read from. Rendering only: no model call, no network, nothing about any
one carrier. Writes out_<tag>/cards.md.

    DYN_TAG=v11 ../.venv/bin/python dyn_cards.py
"""

import json
from collections import Counter

from paths import HERE, OUT, TAG

NS = "*not stated*"


def cell(s: object) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def quoted(quote: str | None, page: int | None) -> str:
    if not quote:
        return ""
    return f"“{cell(quote)}”" + (f" (p{page})" if page else "")


def field(f: dict | None) -> str:
    if not f or f.get("value") in (None, "", "not stated"):
        return NS
    if f.get("quote") == f.get("value"):  # read word for word: shown once, quoted
        return quoted(f["value"], f.get("page"))
    q = quoted(f.get("quote"), f.get("page"))
    return cell(f["value"]) + (f" — {q}" if q else "")


def codes(items: list | None) -> str:
    """A section's codes: plain codes, or {code, quote} as read, shown with the quote."""
    out = [x if isinstance(x, str) else f"`{x.get('code')}` “{cell(x.get('quote'))}”" for x in items or []]
    return ", ".join(out) or "–"


def kept(x: dict) -> str:
    """A passage's territory as stored: what the check kept, and what the page reader claimed when they differ."""
    k = x.get("kept") or {}
    if not k:
        return f"`{x.get('code')}` not kept ({cell(x.get('outcome'))}; read as {x.get('effect')})"
    said = "" if (k.get("code"), k.get("effect")) == (x.get("code"), x.get("effect")) else \
        f" (read as `{x.get('code')}` {x.get('effect')}; the check kept this)"
    return f"`{k.get('code')}` {k.get('effect')}{said}"


def doc_territory(t: dict) -> str:
    parts = []
    for k, name in (("applies_in", "applies"), ("excluded", "excluded"), ("limited", "limited")):
        codes = [x.get("code") for x in t.get(k, [])]
        if codes:
            parts.append(f"{name} {', '.join(codes)}")
    return "; ".join(parts) or NS


def territory_lines(t: dict) -> list[str]:
    out = []
    for k, name in (("applies_in", "Applies in"), ("excluded", "Excluded"), ("limited", "Limited")):
        for x in t.get(k, []):
            out.append(f"  - {name}: `{x.get('code')}` ← “{cell(x.get('printed'))}” — {quoted(x.get('quote'), x.get('page'))}")
    for k, name in (("part", "For a part of the guide only"), ("insured_condition", "A condition on the insured, not territory"),
                    ("disputed", "Disputed"), ("code_not_confirmed", "Code not confirmed"),
                    ("not_territory_by_check", "Not territory (by the check)")):
        for x in t.get(k, []):
            what = f" ({cell(x['part'])})" if x.get("part") else ""
            out.append(f"  - {name}{what}: `{x.get('code')}` {x.get('effect', '')} — {quoted(x.get('quote'), x.get('page'))}"
                       + (f" — why: {cell(x['why'])}" if x.get("why") else ""))
    return out or [f"  - {NS}: the guide states no territory for itself"]


def card(g: str, d: dict) -> list[str]:
    p, st, t = d["profile"], d["stats"], d["profile"]["territory"]
    md = [f"## {cell(d['carrier'])}: {cell((p.get('title') or {}).get('value') or g)}",
          f"`{g}` · {st.get('pages_read')} pages read ({st.get('pages_reread', 0)} read again) · "
          f"{st.get('coverage_pct')}% of words captured", "",
          f"**What it is** (the reader's own words): {cell(p.get('what_it_is') or NS)}", "",
          "| Field | As read |", "|---|---|"]
    for k, name in (("title", "Title"), ("program", "Program"), ("audience", "Audience"), ("effective_date", "Effective date")):
        md.append(f"| {name} | {field(p.get(k))} |")
    md += ["", "**Lines** (printed → shared code)"]
    md += [f"- `{x.get('code')}` ← “{cell(x.get('printed'))}” — {quoted(x.get('quote'), x.get('page'))}" for x in p.get("lines", [])] or [f"- {NS}"]
    md += ["", "**Territory of the whole guide**"] + territory_lines(t)
    if p.get("not_territory"):
        md += ["", "**Set aside as not territory** (words about the company, not where the appetite applies)"]
        md += [f"- {quoted(x.get('quote'), x.get('page'))} — why: {cell(x.get('why'))}" for x in p["not_territory"]]
    if p.get("dropped"):
        md += ["", "**Claims the code checks rejected** (a check can only reject)"]
        md += [f"- {cell(x[0])}: `{x[1]}` {x[2]} — {cell(x[3])}" for x in p["dropped"]]
    tags = t.get("passage_tags", [])
    if tags:
        md += ["", f"**Territory on single passages** ({len(tags)})"]
        md += [f"- “{cell(x.get('text'))[:110]}” → {kept(x)}" for x in tags]
    if p.get("section_lines"):
        md += ["", "**Lines stated by a section**"]
        md += [f"- {cell(h)} → `{c}` ({cover.replace('_', ' ')}, {kept}) — “{cell(qt)}”" for h, c, qt, cover, kept in p["section_lines"]]
    if p.get("column_lines"):
        md += ["", "**Lines of the marked-table columns**: " + "; ".join(f"{cell(h)} → {', '.join(c) or NS}" for h, c in p["column_lines"].items())]
    if d.get("legend"):
        md += ["", "**Legend as read** (mark → meaning as printed → shared scale)"]
        md += [f"- {cell(x.get('mark'))} ({cell(x.get('symbol') or '')}) → “{cell(x.get('meaning'))}” → **{x.get('scale')}**"
               + (f" (role: {x['role']}, not a level; read as {x.get('scale_as_read')})" if x.get("role") else "")
               + f" — {quoted(x.get('quote'), x.get('page'))}; applies to: {cell(x.get('applies_to'))}" for x in d["legend"]]
    if d.get("parameters_named"):
        md += ["", "**Parameters the survey named**"]
        md += [f"- {cell(x.get('name'))}: {cell(x.get('what'))} — {quoted(x.get('quote'), x.get('page'))}" for x in d["parameters_named"]]
    names = Counter(x["parameter"] for x in d["params"] if x.get("parameter"))
    if names:
        md += ["", f"**Parameters read on the pages** ({sum(names.values())} rows, {len(names)} names): "
               + "; ".join(f"{cell(n)} ×{c}" for n, c in names.most_common())]
    kinds = Counter(x.get("kind") for x in d["chunks"] + d["params"])
    items = d["chunks"] + d["params"]
    ss, ls = Counter(x.get("state_source") for x in items), Counter(x.get("line_source") for x in items)
    md += ["", f"**Stored**: {', '.join(f'{k} {v}' for k, v in kinds.most_common())}; statements kept "
           f"{st.get('statements_kept', 0)}; unsettled {st.get('unsettled', 0)}",
           f"**Where each stored item's states came from**: {', '.join(f'{k} {v}' for k, v in ss.most_common())}",
           f"**Where its lines came from**: {', '.join(f'{k} {v}' for k, v in ls.most_common())}"]
    if d.get("sections"):
        md += ["", "**Sections** (heading, page: states / excluded / limited / lines)"]
        md += [f"- {cell(s.get('heading'))}, p{s.get('page')}: " + " / ".join(codes(s.get(k)) for k in ("states", "excluded", "limited", "lines"))
               for s in d["sections"]]
    return md + ["", "---", ""]


def main() -> None:
    guides = list(json.loads((HERE / "guides.json").read_text()))
    docs = {g: json.loads((OUT / f"{g}.json").read_text()) for g in guides}
    md = [f"# Document cards ({TAG}): what the dynamic reader read in each guide", "",
          "One card per guide, built from the run's stored outputs. Every value is shown with the quote and page it "
          "was read from; *not stated* means the guide does not say. Codes are the shared vocabulary (state codes, "
          "US-ALL, US-SOME, line codes, the appetite scale); everything else is as printed.", "",
          "| Guide | Carrier | Pages | Words captured | Territory of the whole guide | Lines | Legend entries | Stored items |",
          "|---|---|---|---|---|---|---|---|"]
    for g, d in docs.items():
        lines = ", ".join(sorted({x.get("code") for x in d["profile"].get("lines", []) if x.get("code")})) or NS
        md.append(f"| `{g}` | {cell(d['carrier'])} | {d['stats'].get('pages_read')} | {d['stats'].get('coverage_pct')}% | "
                  f"{doc_territory(d['profile']['territory'])} | {lines} | {len(d.get('legend', []))} | "
                  f"{len(d['chunks']) + len(d['params'])} |")
    md += ["", "---", ""]
    for g, d in docs.items():
        md += card(g, d)
    (OUT / "cards.md").write_text("\n".join(md))
    print(f"wrote {OUT / 'cards.md'}: {len(docs)} cards, {len(md)} lines")


if __name__ == "__main__":
    main()
