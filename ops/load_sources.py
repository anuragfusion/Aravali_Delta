"""Register GLOBAL sources from ops/global_sources_v2.csv, one wave at a time. Fetches nothing.

    uv run python -m ops.load_sources --carrier "The Hartford" --dry-run
    uv run python -m ops.load_sources --carrier Chubb --carrier AmTrust
    uv run python -m ops.load_sources --parked          # the rows with no carrier (status parked)

Refuses, writing nothing, when: a source still serving has a URL fragment (listed); any carrier the
CSV names, in any wave, is not in the database (listed; carriers come from seeds/carriers.csv,
never from here) or is ambiguous; the CSV is unreadable. One transaction per run, global role.
"""

import argparse
import asyncio
import csv
import sys
from pathlib import Path

from core.config.settings import DbRole, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories.registry import (
    GLOBAL,
    fetch_carrier_ids,
    fetch_fragment_urls,
    upsert_source_spec,
)
from core.sources.registry import SourceSpec, missing_carriers, parse_sources

CSV = Path(__file__).with_name("global_sources_v2.csv")


class DryRun(Exception):
    """Raised inside the transaction so it rolls back."""


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--csv", type=Path, default=CSV)
    wave = p.add_mutually_exclusive_group(required=True)
    wave.add_argument("--carrier", action="append", help="a carrier name, as the CSV writes it")
    wave.add_argument("--parked", action="store_true", help="the rows with no carrier")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


def wave(specs: list[SourceSpec], args: argparse.Namespace) -> list[SourceSpec]:
    if args.parked:
        return [s for s in specs if s.carrier is None]
    unknown = sorted(set(args.carrier) - {s.carrier for s in specs})
    if unknown:
        raise SystemExit(f"--carrier not in the CSV: {unknown}")
    return [s for s in specs if s.carrier in args.carrier]


async def run(args: argparse.Namespace) -> None:
    with args.csv.open(newline="") as f:
        specs = parse_sources(csv.DictReader(f), get_settings().shape_declarers)
    todo = wave(specs, args)
    engine = create_engine(get_settings(), DbRole.GLOBAL)
    try:
        await _write(engine, specs, todo, args.dry_run)
    except DryRun:
        print("dry run: rolled back")
    finally:
        await engine.dispose()
    print(f"{len(todo)} rows")


async def _write(
    engine: AsyncEngine, specs: list[SourceSpec], todo: list[SourceSpec], dry: bool
) -> None:
    async with plain_session(engine) as s:
        fragments = await fetch_fragment_urls(s, GLOBAL)
        if fragments:
            raise SystemExit(
                "sources still serving have a URL fragment:\n  " + "\n  ".join(fragments)
            )
        ids = await fetch_carrier_ids(s, "US")
        missing = missing_carriers(specs, ids)
        twice = sorted({c for c in (x.carrier for x in specs) if c and len(ids.get(c, [])) > 1})
        if missing or twice:
            raise SystemExit(f"carriers missing: {missing}; ambiguous: {twice}")
        for spec in todo:
            cid = ids[spec.carrier][0] if spec.carrier else None
            sid, created = await upsert_source_spec(s, spec, cid)
            print(f"{'new    ' if created else 'updated'} {sid} {spec.carrier} {spec.url}")
        if dry:
            raise DryRun


def main() -> None:
    asyncio.run(run(parse(sys.argv[1:])))


if __name__ == "__main__":
    main()
