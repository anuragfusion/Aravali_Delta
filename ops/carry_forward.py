"""Carry confirmations to a reissued document (ADR 0050 addendum). A named human runs it, never ingest.

    uv run python -m ops.carry_forward list DOCUMENT_ID
    uv run python -m ops.carry_forward apply DOCUMENT_ID --reviewer NAME

`list` is read only: each unconfirmed entry whose kind, mark and wording you confirmed on an older
revision of the same source, with the old value, who and when. `apply` confirms exactly those, each by
the normal definer function, so the reviewer must be in `legend_confirmers`. Runs as the service role.
"""

import argparse
import asyncio
import sys
from collections import Counter
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories import legend
from core.db.repositories.carry_forward import fetch_known_confirmations
from core.enrichment.carry_forward import Proposal, propose


async def propose_for(session: AsyncSession, document_id: UUID) -> list[Proposal]:
    known = await fetch_known_confirmations(session, document_id)
    return propose(known, await legend.fetch_legend_entries(session, document_id))


async def _confirm(s: AsyncSession, p: Proposal, reviewer: str, allowed: Sequence[str]) -> str:
    if p.kind == "legend":
        return await legend.touch_confirm_legend_entry(
            s, p.entry_id, p.values[0], reviewer, allowed
        )
    if len(p.values) == 1:
        return await legend.touch_confirm_lob_entry(s, p.entry_id, p.values[0], reviewer, allowed)
    return await legend.touch_confirm_lob_codes(s, p.entry_id, p.values, reviewer, allowed)


async def apply_carry(
    s: AsyncSession, document_id: UUID, reviewer: str, allowed: Sequence[str]
) -> dict[str, int]:
    """Outcome counts by the definer function's answer; {} when nothing is left to propose."""
    return dict(
        Counter(
            [await _confirm(s, p, reviewer, allowed) for p in await propose_for(s, document_id)]
        )
    )


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.carry_forward")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("document_id", type=UUID)
    a = sub.add_parser("apply")
    a.add_argument("document_id", type=UUID)
    a.add_argument("--reviewer", required=True, help="your name; must be in legend_confirmers")
    return p.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        async with plain_session(engine) as s:
            if args.cmd == "list":
                for p in await propose_for(s, args.document_id):
                    print(p.entry_id, p.kind, p.wording, "/".join(p.values), p.confirmed_by,
                          p.confirmed_at.isoformat(), sep="\t")  # fmt: skip
                return 0
            done = await apply_carry(s, args.document_id, args.reviewer, settings.legend_confirmers)
        print(done or "nothing to carry")
        return 0 if set(done) <= {"confirmed"} else 1
    finally:
        await engine.dispose()


def main() -> None:
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))


if __name__ == "__main__":
    main()
