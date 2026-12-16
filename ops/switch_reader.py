"""Switch named GLOBAL sources from the pattern path to the page reader, or undo it (ADR 0057).

    uv run python -m ops.switch_reader SOURCE_ID ... --reviewer NAME           # dry run
    uv run python -m ops.switch_reader SOURCE_ID ... --reviewer NAME --write   # switch
    uv run python -m ops.switch_reader SOURCE_ID ... --reviewer NAME --undo --write

The switch only records who and when; it starts no run. Afterwards, per source and with approval:
the entries backfill (it now reads the switched source), the person's confirmations (one chance per
document), the preview, then two runs: `ops.rebaseline SOURCE --allow-changes` (the reader's rows go
live beside the pattern rows), then `ops.rebaseline --mode re_enrich SOURCE --allow-changes` (the
pattern rows are superseded away; it keeps the 30% halt, so a release may be needed).

Undo is for BEFORE those runs (the preview failed the per-document gate). After them it clears the
switch but brings no pattern row back at once: the reader's section chunks retire only by two later
confirming crawls (invariant 3), and a re-enrich is refused while they are live.
The reviewer is typed by the person and must be in `legend_confirmers`; there is no default.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from uuid import UUID

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.sources import fetch_source, touch_source_reader_switch


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.switch_reader")
    p.add_argument("sources", nargs="+", type=UUID)
    p.add_argument("--reviewer", required=True, help="your name; must be in legend_confirmers")
    p.add_argument("--undo", action="store_true", help="clear the switch")
    p.add_argument("--write", action="store_true", help="apply; the default is a dry run")
    return p.parse_args(argv)


def refusal(reviewer: str, allowed: Sequence[str]) -> str | None:
    if not reviewer.strip() or reviewer not in allowed:
        return f"refused: the reviewer must be one of {', '.join(allowed)}"
    return None


async def run(args: argparse.Namespace) -> bool:
    settings = get_settings()
    refused = refusal(args.reviewer, settings.legend_confirmers)
    if refused:
        print(refused)
        return False
    engine = create_engine(settings, DbRole.GLOBAL)
    ok, verb, done = True, *(("undo", "undone") if args.undo else ("switch", "switched"))
    try:
        print(f"{'WRITE' if args.write else 'DRY RUN'}: {verb} {len(args.sources)} sources")
        for sid in args.sources:
            async with plain_session(engine) as s:  # one source, one transaction
                source = await fetch_source(s, sid)
                if source is None or source.tenant_id != "GLOBAL":
                    print(f"{sid} refused: not a GLOBAL source")
                    ok = False
                    continue
                now = "switched" if source.reader_switched else "not switched"
                if args.write:
                    await touch_source_reader_switch(s, sid, None if args.undo else args.reviewer)
                print(f"{sid} {done if args.write else verb + ' (dry run)'}; was {now}")
    finally:
        await engine.dispose()
    return ok


def main() -> None:
    sys.exit(0 if asyncio.run(run(parse(sys.argv[1:]))) else 1)


if __name__ == "__main__":
    main()
