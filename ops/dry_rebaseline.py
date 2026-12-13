"""The dry-run re-baseline (parser plan, Phase 0): for every live source, what re-reading the stored
bytes with the code in this checkout would do to the ledger, and whether a guard would stop it.

    uv run python -m ops.dry_rebaseline --out DIR [--carrier NAME] [--url-contains TEXT] [--limit N]

Read-only: nothing is written and no model is called. It is keyed by source, not by run, so it uses
the same building blocks as `core.rederive.rederive_diff` (derive_chunks, diff_chunks,
fetch_chunk_refs) and asks the delta engine's own checks for the halts. Exit 1 if any source would
halt a re-baseline (the same convention as `ops.rebaseline`). Writes `dry_run.json` (with samples),
`summary.csv` and `skipped.json` into DIR.
"""

import argparse
import asyncio
import csv
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import core.ingest as ingest_mod
from core.chunking.version import CHUNKER_VERSION
from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.appetite import fetch_live_row_count
from core.db.repositories.documents import fetch_latest_document
from core.db.repositories.jobs import fetch_chunk_refs
from core.db.repositories.ledger import fetch_live_chunks
from core.db.repositories.reference import fetch_reference
from core.enrichment.appetite_rows import attach_appetite
from core.enrichment.reference import Context
from core.enrichment.run import Env, KnownHashes, enrich_all
from core.hashing.delta import check_absence_halt, check_halt, diff_chunks
from core.hashing.rows_fell import HALT_VERDICTS, rows_verdict
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.ingest import Delta, DeltaConfig, HaltForReview, IncomingChunk, LiveChunk
from core.models.reference import Reference
from core.reading import structure_reader
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store
from ops.reading_report import Target, carrier_names, file_name, targets

PREVIEW = 200  # the most chunk text a sample carries, as in core.rederive
STOPS = frozenset({"vanish", *HALT_VERDICTS})  # halts a re-baseline; the rest is a note


@dataclass(frozen=True)
class DryRun:
    carrier: str
    file: str
    source_id: str
    chunker: str
    live: int
    kept: int
    replaced: int
    new: int  # new chunks that would go live
    quarantined: int  # read again as quarantined (an unreadable table): never live, never indexed
    absent_new: int
    absent_pending: int  # already recorded absent by an earlier run (a re-baseline's leftovers)
    rows_before: int | None
    rows_after: int
    rows_verdict: str  # ADR 0048: ok, no_rows, rows_dropped or rows_vanished
    # vanish and rows_vanished stop a re-baseline; confirm_over_30pct needs a second release later
    halts: list[str]
    samples: dict[str, list[Any]]


@dataclass(frozen=True)
class Deps:
    engine: AsyncEngine
    store: ObjectStore
    settings: Settings
    ref: Reference
    sample: int


def halts(delta: Delta, live_count: int, cfg: DeltaConfig) -> list[str]:
    """Asked through the delta engine's own checks. A re-baseline is exempt from the 30% halt but not
    from the vanish halt; its absences are confirmed by a later crawl, which obeys the 30% rule over
    the source's live chunks then (the old ones still live plus the new)."""
    out = []
    try:
        check_halt(delta, live_count, replace(cfg, override_halt=True))
    except HaltForReview:
        out.append("vanish")
    going_live = sum(1 for c in delta.to_embed if not c.is_quarantined)
    try:
        check_absence_halt(len(delta.absent), live_count + going_live, cfg)
    except HaltForReview:
        out.append("confirm_over_30pct")
    return out


def rows_check(before: int | None, after: int, ratio: float) -> tuple[str, list[str]]:
    verdict = rows_verdict(before, after, ratio)
    return verdict, [verdict] if verdict in HALT_VERDICTS else []


def tally(delta: Delta) -> dict[str, int]:
    pending = sum(1 for o in delta.absent if o.pending_retire_count)
    held = sum(1 for c in delta.to_embed if c.is_quarantined)
    return {
        "kept": len(delta.to_touch),
        "replaced": len(delta.replaced),
        "new": len(delta.to_embed) - held,
        "quarantined": held,
        "absent_new": len(delta.absent) - pending,
        "absent_pending": pending,
    }


def summary_row(d: DryRun) -> dict[str, Any]:
    row = {k: v for k, v in asdict(d).items() if k != "samples"}
    row["halts"] = " ".join(d.halts)
    return row


async def _ledger_state(d: Deps, source_id: UUID) -> tuple[list[LiveChunk], int | None]:
    """The live chunks, and the rows the guard compares against (as `_rows_guard` reads them)."""
    async with plain_session(d.engine) as s:
        live = await fetch_live_chunks(s, source_id)
        latest = await fetch_latest_document(s, source_id)
        before = latest.row_count if latest else None
        if latest is not None and before is None:  # written before the count existed: ask the data
            before = await fetch_live_row_count(s, source_id)
    return live, before


async def _reading(d: Deps, t: Target) -> tuple[list[IncomingChunk], int]:
    """The chunks this checkout makes of the stored bytes, and the appetite rows they draft."""
    data = await d.store.get(t.source.tenant_id, t.object_key)
    authority = ingest_mod.authority_for(t.source.tenant_id, t.source.source_type)
    scope = CallScope(t.source.tenant_id, str(uuid7()))
    cached = structure_reader(d.settings, d.engine, None, scope)  # ADR 0056: never asks the reader
    _, _, chunks = await ingest_mod.derive_chunks(d.settings, data, authority, cached)
    env = Env(None, d.ref, Context(country=t.country), None, enabled=False)  # never called
    enriched = await enrich_all(chunks, KnownHashes(), env, classify=False)
    rowed, _ = attach_appetite(enriched, t.carrier)
    return chunks, sum(len(c.appetite) for c in rowed)


async def _samples(d: Deps, delta: Delta) -> dict[str, list[Any]]:
    n = d.sample
    fresh = [o for o in delta.absent if not o.pending_retire_count][:n]
    ids = [o.chunk_id for o in fresh] + [o.chunk_id for o, _ in delta.replaced[:n]]
    async with plain_session(d.engine) as s:
        found = await fetch_chunk_refs(s, ids, PREVIEW) if ids else {}

    def old(chunk_id: UUID) -> dict[str, str]:
        _, display, body = found.get(chunk_id, ("", "", ""))
        return {"path": display, "text": body}

    def new(c: IncomingChunk) -> dict[str, str]:
        return {"path": c.display_path, "text": c.text[:PREVIEW]}

    return {
        "added": [new(c) for c in delta.to_embed if not c.is_quarantined][:n],
        "absent": [old(o.chunk_id) for o in fresh],
        "replaced": [{"old": old(o.chunk_id), "new": new(c)} for o, c in delta.replaced[:n]],
    }


async def dry_run_one(d: Deps, t: Target) -> DryRun:
    live, before = await _ledger_state(d, t.source.source_id)
    chunks, after = await _reading(d, t)
    delta = diff_chunks(live, chunks)  # hashes and slots only: enrichment never changes them
    verdict, stop = rows_check(before, after, d.settings.rows_fell_ratio)
    cfg = DeltaConfig(d.settings.halt_fraction, d.settings.halt_min_live_chunks)
    return DryRun(
        t.carrier, file_name(t.url), str(t.source.source_id), CHUNKER_VERSION, len(live),
        **tally(delta), rows_before=before, rows_after=after, rows_verdict=verdict,
        halts=halts(delta, len(live), cfg) + stop, samples=await _samples(d, delta),
    )  # fmt: skip


def write(out: Path, runs: Sequence[DryRun], skipped: Sequence[tuple[str, str]]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "dry_run.json").write_text(json.dumps([asdict(r) for r in runs], indent=1))
    rows = [summary_row(r) for r in runs]
    with (out / "summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[k for k in DryRun.__dataclass_fields__ if k != "samples"])
        w.writeheader()
        w.writerows(rows)
    listed = [{"url": url, "why": why} for url, why in skipped]
    (out / "skipped.json").write_text(json.dumps(listed, indent=1))


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="What a re-baseline would do, without doing it.")
    p.add_argument("--out", type=Path, required=True, help="directory for the result")
    p.add_argument("--carrier", help="one GLOBAL carrier's name, as in `carriers`; default all")
    p.add_argument("--url-contains", default="")
    p.add_argument("--limit", type=int, default=0, help="at most N sources (0: all)")
    p.add_argument("--sample", type=int, default=5, help="changed chunks shown per kind")
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE)
    found, skipped = await targets(
        engine, await carrier_names(engine, args.carrier), args.url_contains
    )
    async with plain_session(engine) as s:
        ref = await fetch_reference(s)
    deps = Deps(engine, S3Store(settings), settings, ref, args.sample)
    runs: list[DryRun] = []
    for t in found[: args.limit or None]:
        try:
            r = await dry_run_one(deps, t)
        except ingest_mod.IngestRefused as exc:  # the same refusal the ingest job would record
            skipped.append((t.url, f"refused: {exc.code}"))
            continue
        runs.append(r)
        print(f"{r.carrier[:22]:22} {r.file[:36]:36} live={r.live:4} new={r.new:3} "
              f"replaced={r.replaced:3} absent={r.absent_new:3} {' '.join(r.halts)}")  # fmt: skip
    write(args.out, runs, skipped)
    await engine.dispose()
    stopped = [r for r in runs if STOPS.intersection(r.halts)]
    print(f"{len(runs)} sources, {len(stopped)} would halt, {len(skipped)} skipped; in {args.out}")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
