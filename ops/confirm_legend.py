"""List and confirm legend entries (ADR 0050). A level is set only by a named human, once.

    uv run python -m ops.confirm_legend list DOCUMENT_ID
    uv run python -m ops.confirm_legend confirm ENTRY_ID VALUE [VALUE ...] --reviewer NAME
    uv run python -m ops.confirm_legend queue [--kind legend|heading|lob] [--carrier NAME] [--per-carrier] [--skip-headings]
    uv run python -m ops.confirm_legend confirm-group KIND WORDING VALUE [VALUE ...] --reviewer NAME
        (--carrier NAME | --all-carriers)

`queue` groups every unconfirmed entry on the latest live document of each GLOBAL source by (kind,
wording, carrier); `confirm-group` confirms every unconfirmed entry of one group, each by its own
definer-function call, in one transaction (ADR 0054). `--carrier ''` names the sources with no carrier.

VALUE is a level for a legend or heading entry (exactly one), a line-of-business code for a lob entry
(the database foreign key is the only validation of a code). A printed line that names several lines
may be confirmed with several codes, once (migration 0043): each code gives one row.

Runs as the service role (the only one that may execute confirm_legend_entry and read the table).
The reviewer is typed by the person; there is no default. Exit 0 only for `confirmed`.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from core.config.settings import DbRole, Settings, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.legend import (
    LEVELS,
    fetch_legend_entries,
    fetch_legend_entry_kind,
    touch_confirm_legend_entry,
    touch_confirm_lob_codes,
    touch_confirm_lob_entry,
)
from ops.legend_queue import GroupRequest, Refused, confirm_group, queue

CODE_FKS = ("document_legend_entries_code_fkey", "legend_entry_codes_code_fkey")
KINDS = ("legend", "heading", "lob")


def constraint_name(exc: IntegrityError) -> str | None:
    """The violated constraint; asyncpg's error is the adapter's `__cause__`."""
    for e in (exc.orig, getattr(exc.orig, "__cause__", None)):
        if (name := getattr(e, "constraint_name", None)) is not None:
            return str(name)
    return None


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.confirm_legend")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("document_id", type=UUID)
    c = sub.add_parser("confirm")
    c.add_argument("entry_id", type=UUID)
    c.add_argument("value", nargs="+", help="a level, or for a lob entry one or more lob_codes")
    c.add_argument("--reviewer", required=True, help="your name; must be in legend_confirmers")
    qp = sub.add_parser("queue")
    qp.add_argument("--kind", choices=KINDS)
    qp.add_argument("--carrier")
    qp.add_argument("--skip-headings", action="store_true", help="leave out heading entries")
    qp.add_argument(
        "--per-carrier", action="store_true", help="do not merge one wording over carriers"
    )
    g = sub.add_parser("confirm-group")
    g.add_argument("kind", choices=KINDS)
    g.add_argument("wording")
    g.add_argument("value", nargs="+", help="a level, or for a lob group one or more lob_codes")
    g.add_argument("--reviewer", required=True, help="your name; must be in legend_confirmers")
    who = g.add_mutually_exclusive_group(required=True)
    who.add_argument("--carrier", help="the carrier the wording is confirmed for ('' = none named)")
    who.add_argument("--all-carriers", action="store_true",
                     help="you state the wording means the same for every carrier")  # fmt: skip
    return p.parse_args(argv)


async def confirm(s: AsyncSession, args: argparse.Namespace, settings: Settings) -> str:
    """Picks the function by the entry's kind. A refused code is one line, never SQL."""
    allowed = settings.legend_confirmers
    kind = await fetch_legend_entry_kind(s, args.entry_id)
    if kind is None:
        return "refused: no such entry"
    values: list[str] = args.value
    if kind != "lob":
        if len(values) != 1 or values[0] not in LEVELS:
            return f"refused: one level, one of {', '.join(LEVELS)}"
        return await touch_confirm_legend_entry(s, args.entry_id, values[0], args.reviewer, allowed)
    try:
        async with s.begin_nested():
            if len(values) == 1:
                return await touch_confirm_lob_entry(
                    s, args.entry_id, values[0], args.reviewer, allowed
                )
            return await touch_confirm_lob_codes(s, args.entry_id, values, args.reviewer, allowed)
    except IntegrityError as exc:
        return code_refusal(exc, values)


def code_refusal(exc: IntegrityError, values: list[str]) -> str:
    if constraint_name(exc) in CODE_FKS:
        named = values[0] if len(values) == 1 else values
        return f"refused: {named!r} is not a code in lines_of_business; add it there first"
    return "refused: the database refused this value"


async def run_group(engine: AsyncEngine, args: argparse.Namespace, settings: Settings) -> int:
    """One transaction for the whole group: a refusal or an unknown code rolls all of it back."""
    req = GroupRequest(args.kind, args.wording, tuple(args.value),
                       None if args.all_carriers else args.carrier, args.reviewer)  # fmt: skip
    try:
        async with plain_session(engine) as s:
            done = await confirm_group(s, req, settings.legend_confirmers)
    except Refused as r:
        print(r)
        return 1
    except IntegrityError as exc:
        print(code_refusal(exc, args.value))
        return 1
    print(f"confirmed {len(done)} entries on {len({e.document_id for e in done})} documents")
    for e in done:
        print(e.document_id, f"p{e.page}", e.entry_id, e.url or "-", sep="\t")
    return 0


async def run(args: argparse.Namespace, settings: Settings) -> int:
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        if args.cmd == "confirm-group":
            return await run_group(engine, args, settings)
        async with plain_session(engine) as s:
            if args.cmd == "queue":
                print(await queue(s, args.kind, args.carrier, args.per_carrier, args.skip_headings))
                return 0
            if args.cmd == "list":
                for e in await fetch_legend_entries(s, args.document_id):
                    ev = e.evidence if len(e.evidence) <= 60 else e.evidence[:57] + "..."
                    print(e.entry_id, e.page, e.kind, e.mark, e.mark_is_hint, e.wording, repr(ev),
                          e.level or e.code or "unconfirmed", e.confirmed_by or "-", sep="\t")  # fmt: skip
                return 0
            out = await confirm(s, args, settings)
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
