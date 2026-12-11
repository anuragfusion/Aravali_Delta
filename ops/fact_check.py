"""The fact check (parser plan, Phase 0): is each known fact still stored whole in one live chunk?

    uv run python -m ops.fact_check --facts ops/reading_facts.jsonl --out DIR [--compare OLD_DIR]

A report for now, not a gate. Every fact carries `reviewed`: the facts in ops/reading_facts.jsonl were
read from rendered pages by Claude agents and no person has checked them yet, so none may gate a
release until it is reviewed. Read-only: nothing is written to the database or the store and no model
is called. For each fact the quote is first looked for in the PDF's own text (its page, or elsewhere
in the document), then in the live chunks the code in this checkout makes:

  intact   the whole quote, in order, inside one live chunk (punctuation and spacing ignored)
  garbled  every word in one chunk, but not in order (two columns read straight across, say)
  split    every word somewhere in the document's live chunks, never all in one
  missing  a word in no live chunk

Writes facts_report.json, summary.csv, unmatched.json and, with --compare, compare.json into DIR.
"""

import argparse
import asyncio
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.reference import fetch_reference
from core.enrichment.reference import Context
from core.enrichment.run import Env, KnownHashes, enrich_all
from core.models.reference import Reference
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store
from ops.reading_report import Target, carrier_names, file_name, targets

STATUSES = ("intact", "garbled", "split", "missing")  # best first
_ALNUM = re.compile(r"[0-9a-z]+")


@dataclass(frozen=True)
class Fact:
    carrier: str
    file: str
    page: int
    area: str
    fact: str
    quote: str
    visual: bool  # read from a mark or an image: text alone cannot show it
    reviewed: bool  # a person has checked it against the page; only then may it gate


def load_facts(path: Path) -> list[Fact]:
    out = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        out.append(
            Fact(r["carrier"], r["file"], int(r["page"]), r["area"], r["fact"], r["quote"],
                 bool(r["visual"]), bool(r.get("reviewed", False)))
        )  # fmt: skip
    return out


def fact_id(f: Fact) -> str:
    return hashlib.sha256(f"{f.file}\x1f{f.page}\x1f{f.quote}".encode()).hexdigest()[:12]


def _tokens(text: str) -> list[str]:
    return _ALNUM.findall(text.lower())


def file_key(name: str) -> str:
    """A URL escapes a space as %20 and the facts file as _20: compare letters and digits only."""
    return "".join(_tokens(name))


def quote_found(quote: str, page_text: str, doc_text: str) -> str:
    """Is the quote printed in the PDF: every word on its stated page, else anywhere in the document."""
    words = set(_tokens(quote))
    if words and words <= set(_tokens(page_text)):
        return "page"
    if words and words <= set(_tokens(doc_text)):
        return "document"
    return "no"


def status(quote: str, chunk_texts: Sequence[str]) -> str:
    words = set(_tokens(quote))
    if not words:
        return "missing"
    whole = "".join(_tokens(quote))
    if any(whole in "".join(_tokens(t)) for t in chunk_texts):
        return "intact"
    sets = [set(_tokens(t)) for t in chunk_texts]
    if any(words <= s for s in sets):
        return "garbled"
    return "split" if words <= set().union(*sets) else "missing"


def compare(old: Mapping[str, str], new: Mapping[str, str]) -> dict[str, list[str]]:
    """Fact ids whose status changed between two runs, by direction."""
    rank = {s: i for i, s in enumerate(STATUSES)}
    both = sorted(old.keys() & new.keys())
    return {
        "worse": [k for k in both if rank[new[k]] > rank[old[k]]],
        "better": [k for k in both if rank[new[k]] < rank[old[k]]],
        "gone": sorted(old.keys() - new.keys()),
        "added": sorted(new.keys() - old.keys()),
    }


def summary_rows(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    by: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for r in results:
        by[(r["carrier"], r["file"])].append(r)
    rows = []
    for (carrier, file), rs in sorted(by.items()):
        n = Counter(r["status"] for r in rs)
        rows.append(
            {"carrier": carrier, "file": file, "facts": len(rs), **{s: n[s] for s in STATUSES},
             "quote_not_in_pdf": sum(r["quote_found"] == "no" for r in rs),
             "visual": sum(bool(r["visual"]) for r in rs),
             "reviewed": sum(bool(r["reviewed"]) for r in rs)}
        )  # fmt: skip
    return rows


async def check_document(
    settings: Settings, store: ObjectStore, ref: Reference, t: Target, facts: Sequence[Fact]
) -> list[dict[str, Any]]:
    """The facts of one document against the live chunks this checkout makes of its stored bytes."""
    data = await store.get(t.source.tenant_id, t.object_key)
    authority = ingest_mod.authority_for(t.source.tenant_id, t.source.source_type)
    doc, _, chunks = await ingest_mod.derive_chunks(settings, data, authority)
    env = Env(None, ref, Context(country=t.country), None, enabled=False)  # never called
    enriched = await enrich_all(chunks, KnownHashes(), env, classify=False)
    texts = [f"{c.display_path} {c.text}" for c in enriched if not c.is_quarantined]
    pages = {p.number: " ".join(w.text for w in p.words) for p in doc.pages}
    whole = " ".join(pages.values())
    return [
        {"id": fact_id(f), **asdict(f), "status": status(f.quote, texts),
         "quote_found": quote_found(f.quote, pages.get(f.page, ""), whole)}
        for f in facts
    ]  # fmt: skip


def write(
    out: Path,
    results: Sequence[Mapping[str, Any]],
    diff: dict[str, list[str]] | None,
    unmatched: Sequence[str],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "facts_report.json").write_text(json.dumps(list(results), indent=1))
    rows = summary_rows(results)
    with (out / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["carrier", "file", "facts"])
        w.writeheader()
        w.writerows(rows)
    (out / "unmatched.json").write_text(json.dumps(list(unmatched), indent=1))
    if diff is not None:
        (out / "compare.json").write_text(json.dumps(diff, indent=1))


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Is each known fact still whole in one live chunk?")
    p.add_argument("--facts", type=Path, required=True, help="JSONL, one fact per line")
    p.add_argument("--out", type=Path, required=True, help="directory for the report")
    p.add_argument("--compare", type=Path, help="an earlier report's directory, to list changes")
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    facts = load_facts(args.facts)
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE)
    found, _ = await targets(engine, await carrier_names(engine, None), "")
    by_key = {file_key(file_name(t.url)): t for t in found}
    async with plain_session(engine) as s:
        ref = await fetch_reference(s)
    grouped: dict[str, list[Fact]] = defaultdict(list)
    for f in facts:
        grouped[file_key(f.file)].append(f)
    store, results, unmatched = S3Store(settings), [], []
    for key, group in sorted(grouped.items()):
        t = by_key.get(key)
        if t is None:  # the document is not live here: its facts are listed, not judged
            unmatched.append(group[0].file)
            continue
        results += await check_document(settings, store, ref, t, group)
    await engine.dispose()
    diff = None
    if args.compare:
        old = json.loads((args.compare / "facts_report.json").read_text())
        diff = compare({r["id"]: r["status"] for r in old}, {r["id"]: r["status"] for r in results})
    write(args.out, results, diff, unmatched)
    n = Counter(r["status"] for r in results)
    print(f"{len(results)} facts: " + ", ".join(f"{s} {n[s]}" for s in STATUSES)
          + f"; quote not in the PDF {sum(r['quote_found'] == 'no' for r in results)}"
          + f"; unmatched documents {len(unmatched)}; reviewed {sum(r['reviewed'] for r in results)}")  # fmt: skip
    if diff is not None:
        print("since --compare: " + ", ".join(f"{k} {len(v)}" for k, v in diff.items()))
    return 0  # a report: it never fails a run until reviewed facts make it a gate


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
