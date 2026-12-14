"""Print what an ingest batch left behind, after every batch (owner ruling 2026-12-09, ADR 0048).

The ops view is where flags live and nobody reads it (26 runs sat three days), and there is no alerting
yet. So the numbers are printed to the terminal that ran the batch. A zero is printed too: a line that
appears only when it is wrong cannot be told from a script that did not run.

    uv run python -m ops.batch_signals [--list-empty]

--list-empty prints the pages behind reader_empty_with_pattern_rows (source_id, page, rows) instead:
a person chooses from them what to read again with ops.reread_pages.
"""

import sys
from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncEngine

from core.db import plain_session
from core.db.repositories.ops import fetch_batch_signals, fetch_reader_empty_pages

SIGNALS = (
    "no_rows", "rows_dropped", "shapes_none", "shapes_unrecorded", "quarantined", "retry_orphans",
    "prose_declared", "parked_chunks", "row_note_unmatched_acronym", "reader_pages_unread",
    "reader_rows", "reader_rows_no_code", "reader_grid_unknown", "reader_grid_unmeasurable",
    "reader_grid_near_miss", "reader_grid_key_incomplete", "reader_empty_with_pattern_rows",
)  # fmt: skip


def format_signals(counts: Mapping[str, int]) -> list[str]:
    """A missing signal is a KeyError, never a zero (invariant 17): a count that was not computed
    must not look clean."""
    return [f"{'!' if counts[name] else ' '} {name:<27} {counts[name]}" for name in SIGNALS]


async def print_signals(engine: AsyncEngine, rows_fell_ratio: float) -> None:
    async with plain_session(engine) as s:
        counts = await fetch_batch_signals(s, rows_fell_ratio)
    print("-- signals after this batch (! = above zero) --")
    print("\n".join(format_signals(counts)))


def main() -> None:
    import asyncio

    from core.config.settings import DbRole, get_settings
    from core.db import create_engine

    async def run() -> None:
        settings = get_settings()
        engine = create_engine(settings, DbRole.SERVICE)
        try:
            if "--list-empty" in sys.argv[1:]:  # the pages behind reader_empty_with_pattern_rows
                print("\n".join(await list_empty(engine)))
            else:
                await print_signals(engine, settings.rows_fell_ratio)
        finally:
            await engine.dispose()

    asyncio.run(run())


async def list_empty(engine: AsyncEngine) -> list[str]:
    """The pages behind reader_empty_with_pattern_rows, for a person to choose from."""
    async with plain_session(engine) as s:
        pages = await fetch_reader_empty_pages(s)
    return ["source_id\tpage\trows"] + [f"{p.source_id}\t{p.page}\t{p.rows}" for p in pages]


if __name__ == "__main__":
    main()
