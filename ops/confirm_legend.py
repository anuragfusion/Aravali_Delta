"""List and confirm legend entries (ADR 0050). A level is set only by a named human, once.

    uv run python -m ops.confirm_legend list DOCUMENT_ID
    uv run python -m ops.confirm_legend confirm ENTRY_ID LEVEL --reviewer NAME

Runs as the service role (the only one that may execute confirm_legend_entry and read the table).
The reviewer is typed by the person; there is no default. Exit 0 only for `confirmed`.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from core.config.settings import DbRole, Settings, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.legend import LEVELS, fetch_legend_entries, touch_confirm_legend_entry


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.confirm_legend")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("document_id", type=UUID)
    c = sub.add_parser("confirm")
    c.add_argument("entry_id", type=UUID)
    c.add_argument("level", choices=LEVELS)
    c.add_argument("--reviewer", required=True, help="your name; must be in legend_confirmers")
    return p.parse_args(argv)


async def run(args: argparse.Namespace, settings: Settings) -> int:
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        async with plain_session(engine) as s:
            if args.cmd == "list":
                for e in await fetch_legend_entries(s, args.document_id):
                    ev = e.evidence if len(e.evidence) <= 60 else e.evidence[:57] + "..."
                    print(e.entry_id, e.page, e.kind, e.mark, e.mark_is_hint, e.wording, repr(ev),
                          e.level or "unconfirmed", e.confirmed_by or "-", sep="\t")  # fmt: skip
                return 0
            out = await touch_confirm_legend_entry(
                s, args.entry_id, args.level, args.reviewer, settings.legend_confirmers
            )
        if out == "not_allowed":
            print("not_allowed: reviewer is not in legend_confirmers; nothing was written")
        else:
            print(out)
        return 0 if out == "confirmed" else 1
    finally:
        await engine.dispose()


def main() -> None:
    sys.exit(asyncio.run(run(parse(sys.argv[1:]), get_settings())))


if __name__ == "__main__":
    main()
