"""Pictures of a few cells per mark group, so a person can confirm what each group means (ADR 0058 option 1).

    uv run python -m ops.mark_crops SOURCE_ID OUT_DIR [--per-group 3] [--blind]

Reads the STORED replies only (asks no model), renders only the pages holding the chosen cells and
saves one PNG per cell: OUT_DIR/<group>/p<page>_<n>.png. For each group it prints the key, the cell
count, the queued entry id (if the entries are queued) and the confirm command. Writes nothing to the
database. The document's legend wordings are printed as hints only: a person decides the level.
"""

import argparse
import asyncio
import io
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import Image

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.legend import fetch_legend_entries
from core.enrichment.grid_rows import CellMeaning
from core.enrichment.mark_groups import KIND, PREFIX
from core.enrichment.reader_ingest import ReaderGiven, gate_open, llm_read_silent
from core.models.blocks import BBox
from core.models.context import GLOBAL
from ops.backfill_reader_entries import NoModel, load_reading, missing_pages

PAD = 6.0  # points around a cell, so the person sees its row and column edges
Example = tuple[int, CellMeaning]  # (page, cell)


def _field(cell: CellMeaning, name: str) -> str | None:
    return next((v for k, v in cell.evidence if k == name), None)


def ink_of(cell: CellMeaning) -> float:
    """The measured ink from the cell signature 'glyph|colour|ink'; 0 when the mark is a glyph."""
    ink = (_field(cell, "cell_signature") or "").rpartition("|")[2]
    return float(ink) if ink else 0.0


def box_of(cell: CellMeaning) -> BBox | None:
    raw = _field(cell, "cell_box")
    return None if raw is None else BBox(*(float(v) for v in raw.split(",")))


def examples(
    cells: Mapping[int, Sequence[CellMeaning]], per_group: int
) -> dict[str, list[Example]]:
    """Per group: up to `per_group` cells spread from the lowest to the highest ink, so the person
    sees the edges of the group, not only its middle."""
    groups: dict[str, list[Example]] = {}
    for page in sorted(cells):
        for c in cells[page]:
            if c.wording and c.wording.startswith(PREFIX) and box_of(c) is not None:
                groups.setdefault(c.wording, []).append((page, c))
    out = {}
    for key, got in groups.items():
        got.sort(key=lambda e: ink_of(e[1]))
        n = min(per_group, len(got))
        picks = sorted({round(i * (len(got) - 1) / max(n - 1, 1)) for i in range(n)})
        out[key] = [got[i] for i in picks]
    return out


def pixel_box(box: BBox, scale: float, pad: float = PAD) -> tuple[int, int, int, int]:
    return (
        max(0, int((box.x0 - pad) * scale)),
        max(0, int((box.y0 - pad) * scale)),
        math.ceil((box.x1 + pad) * scale),
        math.ceil((box.y1 + pad) * scale),
    )


def counts(cells: Mapping[int, Sequence[CellMeaning]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in (c for cs in cells.values() for c in cs):
        if c.wording and c.wording.startswith(PREFIX):
            out[c.wording] = out.get(c.wording, 0) + 1
    return out


async def save(
    cells: Mapping[int, Sequence[CellMeaning]],
    got: Any,
    queued: Mapping[str, Any],
    args: argparse.Namespace,
) -> None:
    """Crop and save the chosen cells, and print each group with its entry and confirm command."""
    picked = examples(cells, args.per_group)
    pngs = await got.render(sorted({p for ex in picked.values() for p, _ in ex}))
    widths = {p.number: p.width for p in got.doc.pages}
    for n, (key, ex) in enumerate(sorted(picked.items()), 1):
        folder = args.out / f"group{n}"
        folder.mkdir(parents=True, exist_ok=True)
        for i, (page, cell) in enumerate(ex, 1):
            im = Image.open(io.BytesIO(pngs[page]))
            box = box_of(cell)
            assert box is not None  # examples() keeps only cells with a box
            im.crop(pixel_box(box, im.width / widths[page])).save(folder / f"p{page}_{i}.png")
        entry = queued.get(key)
        print(f"group{n}: {key} | {counts(cells)[key]} cells | pictures in {folder}")
        if entry is None:
            print("  not queued yet: run ops.backfill_reader_entries --write first")
        elif entry.level is not None:
            print(f"  confirmed {entry.level} by {entry.confirmed_by}")
        else:
            print(
                f"  uv run python -m ops.confirm_legend confirm {entry.entry_id} LEVEL --reviewer NAME"
            )


async def run(args: argparse.Namespace) -> int:
    from core.storage.s3 import S3Store

    settings = get_settings()
    engine = create_engine(settings, DbRole.SERVICE, pool_size=1)
    try:
        got = await load_reading(engine, S3Store(settings), settings, args.source, args.blind)
        if isinstance(got, str):
            print(f"skipped: {got}")
            return 1
        if not got.cfg.tables:
            print("skipped: the tables half is off (READER_TABLES_ENABLED)")
            return 1
        if not gate_open(GLOBAL, settings.reader_ingest_enabled, got.chunks):
            print(
                "skipped: gate closed (not switched, or the pattern path drafts rows; try --blind)"
            )
            return 1
        if missing := missing_pages(got.doc, got.stored, ("tables",)):
            print(f"skipped: missing stored tables replies on pages {missing}")
            return 1
        given = ReaderGiven(dict(got.stored), {}, got.render)
        res = await llm_read_silent(NoModel(), got.doc, got.chunks, got.cfg, given)
        async with plain_session(engine) as s:
            queued = {
                e.wording: e
                for e in await fetch_legend_entries(s, got.document_id)
                if e.kind == KIND
            }
            hints = sorted(
                {
                    e.wording
                    for e in await fetch_legend_entries(s, got.document_id)
                    if e.kind == "legend"
                }
            )
    finally:
        await engine.dispose()
    await save(res.cells, got, queued, args)
    print("legend wordings on this document (hints only):", "; ".join(hints) or "none")
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ops.mark_crops")
    p.add_argument("source", type=UUID)
    p.add_argument("out", type=Path)
    p.add_argument("--per-group", type=int, default=3)
    p.add_argument("--blind", action="store_true", help="read as if switched, without switching it")
    return p.parse_args(argv)


def main() -> None:
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))


if __name__ == "__main__":
    main()
