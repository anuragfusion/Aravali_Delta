"""The reading report (parser plan, Phase 0): for every live GLOBAL document, read the stored bytes
with the ingest job's own code and say where every run of text went, so a chunker change shows up as a
number per document before anyone ships it.

    uv run python -m ops.reading_report --out DIR [--carrier NAME] [--url-contains TEXT] [--limit N]

Read-only: nothing is written to the database or the object store, and no model is called (tiers 1
and 2 only, as `enrich_all(classify=False)` runs them). Run it where Settings reach Postgres and the
object store. Writes one JSON per document, `summary.csv` and `skipped.json` into DIR.
"""

import argparse
import asyncio
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import core.ingest as ingest_mod
from core.chunking.checks import account_words
from core.chunking.chunk import furniture
from core.chunking.document import boilerplate
from core.chunking.version import CHUNKER_VERSION
from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.crawl import fetch_fetch_targets
from core.db.repositories.documents import fetch_global_source_carriers, fetch_latest_document
from core.db.repositories.reference import (
    fetch_carrier_country,
    fetch_carrier_name,
    fetch_reference,
)
from core.db.repositories.runs import fetch_last_write
from core.db.repositories.sources import fetch_source
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.reference import Context, DocScope
from core.enrichment.run import Env, KnownHashes, enrich_all
from core.models.blocks import ParsedDocument
from core.models.ingest import IncomingChunk, SourceRow
from core.models.reference import Reference
from core.models.tables import PageAccount
from core.parsing.profile import measure
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store

FIELDS = ("words", "in_table", "quarantined", "in_chunk", "furniture", "rotated", "unaccounted")
PROFILE = ("body_height", "body_share", "body_gap", "tolerance_share")
SUMMARY = (
    "carrier",
    "file",
    "pages",
    *FIELDS,
    "unaccounted_share",
    "chunks",
    "title_scope",
    *PROFILE,
)
# The fixed line grouping in core/parsing/prose.py (`_LINE_TOL`) today, in points. Reported as a share of
# each document's measured body height until a rule reads the profile instead (ADR 0050, 0051).
LINE_TOLERANCE_TODAY = 3.0


@dataclass(frozen=True)
class Target:
    """One live document and the stored bytes its last writing run read."""

    carrier: str
    url: str
    source: SourceRow
    document_id: UUID
    object_key: str
    country: str | None


@dataclass(frozen=True)
class DocReport:
    carrier: str
    file: str
    source_id: str
    document_id: str
    chunker: str
    pages: int
    totals: dict[str, float]
    chunks_by_kind: dict[str, int]
    title_scope: list[str] | None  # the states the title rule gives the whole document
    title_evidence: str | None
    table_row_hashes: list[str]  # the gate: a prose fix must leave these exactly as they are
    accounts: list[PageAccount]
    chunks: list[dict[str, Any]]
    profile: dict[str, Any]  # the document profile (ADR 0050), measured and not yet used


def file_name(url: str) -> str:
    return url.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or url


def totals(accounts: Sequence[PageAccount]) -> dict[str, float]:
    t: dict[str, float] = {f: sum(getattr(a, f) for a in accounts) for f in FIELDS}
    t["unaccounted_share"] = round(t["unaccounted"] / t["words"], 4) if t["words"] else 0.0
    return t


def chunk_facts(c: IncomingChunk) -> dict[str, Any]:
    """What enrichment read from one chunk: the facts a chunker change can move."""
    codes = (c.provenance.get("class_codes") or {}).get("value")
    return {
        "hash": c.chunk_hash, "kind": c.chunk_kind, "page": c.page_start, "path": c.display_path,
        "quarantined": c.quarantine_reason if c.is_quarantined else None,
        "mode": c.jurisdiction_mode, "states": list(c.jurisdictions),
        "effective_date": c.effective_date.isoformat() if c.effective_date else None,
        "class_codes": codes,
    }  # fmt: skip


def build_report(
    t: Target,
    doc: ParsedDocument,
    chunks: Sequence[IncomingChunk],
    accounts: Sequence[PageAccount],
    scope: DocScope | None,
) -> DocReport:
    kinds = Counter(c.chunk_kind + (" (quarantined)" if c.is_quarantined else "") for c in chunks)
    rows = sorted(c.chunk_hash for c in chunks if c.chunk_kind == "table_row")
    return DocReport(
        t.carrier, file_name(t.url), str(t.source.source_id), str(t.document_id), CHUNKER_VERSION,
        len(doc.pages), totals(accounts), dict(sorted(kinds.items())),
        None if scope is None else sorted(scope.jurisdictions),
        None if scope is None else scope.evidence,
        rows, list(accounts), [chunk_facts(c) for c in chunks], asdict(measure(doc)),
    )  # fmt: skip


def profile_row(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile beside today's fixed constant: a 3.0 pt line tolerance is a third of a 9 pt body
    line but a fifth of a 15 pt one."""
    height = profile["body"]["height"] if profile["body"] else None
    share = round(LINE_TOLERANCE_TODAY / height, 2) if height else None
    return {"body_height": height, "body_share": profile["body_share"],
            "body_gap": profile["body_gap"], "tolerance_share": share}  # fmt: skip


def summary_row(r: DocReport) -> dict[str, Any]:
    return {"carrier": r.carrier, "file": r.file, "pages": r.pages, **r.totals,
            "chunks": sum(r.chunks_by_kind.values()), "title_scope": " ".join(r.title_scope or []),
            **profile_row(r.profile)}  # fmt: skip


def write(out: Path, reports: Sequence[DocReport], skipped: Sequence[tuple[str, str]]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for r in reports:
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{r.carrier}__{r.file}")[:140]
        (out / f"{name}__{r.source_id[:8]}.json").write_text(
            json.dumps(asdict(r), indent=1, default=str)
        )
    with (out / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY)
        w.writeheader()
        w.writerows(summary_row(r) for r in reports)
    listed = [{"url": url, "why": why} for url, why in skipped]
    (out / "skipped.json").write_text(json.dumps(listed, indent=1))


async def carrier_names(engine: AsyncEngine, named: str | None) -> list[str]:
    if named:
        return [named]
    async with plain_session(engine) as s:
        ids = sorted(set((await fetch_global_source_carriers(s)).values()))
        names = [await fetch_carrier_name(s, i) for i in ids]
    return sorted({n for n in names if n})


async def targets(
    engine: AsyncEngine, names: Sequence[str], url_contains: str
) -> tuple[list[Target], list[tuple[str, str]]]:
    """Sources that serve (active or degraded) with a live document and an `ok` run that wrote it."""
    found: list[Target] = []
    skipped: list[tuple[str, str]] = []
    async with plain_session(engine) as s:
        for name in names:
            for ft in await fetch_fetch_targets(s, name):
                if url_contains not in ft.url or not ft.has_document:
                    continue
                source = await fetch_source(s, ft.source_id)
                doc = await fetch_latest_document(s, ft.source_id)
                last = await fetch_last_write(s, ft.source_id)
                if source is None or doc is None or last is None:
                    skipped.append((ft.url, "no live document, or no ok run that wrote it"))
                    continue
                cid = source.carrier_id
                country = await fetch_carrier_country(s, cid) if cid else None
                found.append(
                    Target(name, ft.url, source, doc.document_id, last.object_key, country)
                )
    return found, skipped


async def read_one(settings: Settings, store: ObjectStore, ref: Reference, t: Target) -> DocReport:
    data = await store.get(t.source.tenant_id, t.object_key)
    authority = ingest_mod.authority_for(t.source.tenant_id, t.source.source_type)
    doc, analysis, chunks = await ingest_mod.derive_chunks(settings, data, authority)
    ctx = Context(country=t.country)
    env = Env(None, ref, ctx, None, enabled=False)  # no gateway: classify=False never calls it
    enriched = await enrich_all(chunks, KnownHashes(), env, classify=False)
    furn = furniture(doc, analysis, boilerplate(doc))  # the sets the chunker used
    accounts = account_words(doc.pages, analysis.matrices, enriched, furn)
    scope = find_doc_scope(chunks, ref, ctx)  # on the chunks before enrichment, as enrich_all does
    return build_report(t, doc, enriched, accounts, scope)


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Where every run of text in the live corpus went.")
    p.add_argument("--out", type=Path, required=True, help="directory for the report")
    p.add_argument("--carrier", help="one GLOBAL carrier's name, as in `carriers`; default all")
    p.add_argument("--url-contains", default="")
    p.add_argument("--limit", type=int, default=0, help="read at most N documents (0: all)")
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE)
    store = S3Store(settings)
    found, skipped = await targets(
        engine, await carrier_names(engine, args.carrier), args.url_contains
    )
    async with plain_session(engine) as s:
        ref = await fetch_reference(s)
    reports: list[DocReport] = []
    for t in found[: args.limit or None]:
        try:
            r = await read_one(settings, store, ref, t)
        except ingest_mod.IngestRefused as exc:  # the same refusal the ingest job would record
            skipped.append((t.url, f"refused: {exc.code}"))
            continue
        reports.append(r)
        share = r.totals["unaccounted_share"]
        print(
            f"{r.carrier[:22]:22} {r.file[:40]:40} runs={r.totals['words']:>6.0f} unaccounted={share:.3f}"
        )
    write(args.out, reports, skipped)
    await engine.dispose()
    print(f"{len(reports)} documents read, {len(skipped)} skipped; report in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
