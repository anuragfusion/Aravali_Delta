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
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import Image

from core.chunking.render import DARK, TOLERANCE
from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.legend import LEVELS, fetch_legend_entries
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


def colour_of(key: str) -> str | None:
    """The group's colour from its key ('mark glyph u2022 aa0000', 'mark drawn aa0000 ink 5');
    None when the mark has no colour ('none'): then its dark pixels are counted."""
    parts = key.split()
    colour = parts[2] if parts[1] == "drawn" else parts[-1]
    return None if colour == "none" else colour


def mark_pixels(page: Image.Image, box: tuple[int, int, int, int], colour: str | None) -> int:
    """Pixels of the group's colour inside a cell (an RGB page). The same for a glyph and a drawn
    mark, so a hollow and a filled mark, or a mark and an empty cell, land far apart."""
    raw = page.crop(box).tobytes()
    px = zip(raw[0::3], raw[1::3], raw[2::3], strict=True)
    if colour is None:
        return sum(1 for p in px if max(p) < DARK)
    want = tuple(int(colour[i : i + 2], 16) for i in (0, 2, 4))
    return sum(1 for p in px if all(abs(a - b) <= TOLERANCE for a, b in zip(p, want, strict=True)))


def box_of(cell: CellMeaning) -> BBox | None:
    raw = _field(cell, "cell_box")
    return None if raw is None else BBox(*(float(v) for v in raw.split(",")))


def groups_of(cells: Mapping[int, Sequence[CellMeaning]]) -> dict[str, list[Example]]:
    groups: dict[str, list[Example]] = {}
    for page in sorted(cells):
        for c in cells[page]:
            if c.wording and c.wording.startswith(PREFIX) and box_of(c) is not None:
                groups.setdefault(c.wording, []).append((page, c))
    return groups


def examples(
    groups: Mapping[str, Sequence[Example]], size: Callable[[str, Example], int], per_group: int
) -> dict[str, list[Example]]:
    """Per group: up to `per_group` cells spread from the smallest to the largest mark (`size`), so
    the person sees the edges of the group, not only its middle."""
    out = {}
    for key, cells in groups.items():
        got = sorted(cells, key=lambda e: size(key, e))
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


async def save(
    cells: Mapping[int, Sequence[CellMeaning]],
    got: Any,
    queued: Mapping[str, Any],
    args: argparse.Namespace,
) -> None:
    """Crop and save the chosen cells, and print each group with its mark sizes, entry and command."""
    groups = groups_of(cells)
    pngs = await got.render(sorted({p for g in groups.values() for p, _ in g}))
    widths = {p.number: p.width for p in got.doc.pages}
    pages = {n: Image.open(io.BytesIO(png)).convert("RGB") for n, png in pngs.items()}

    def at(e: Example, pad: float = 0.0) -> tuple[int, int, int, int]:
        box = box_of(e[1])
        assert box is not None  # groups_of() keeps only cells with a box
        return pixel_box(box, pages[e[0]].width / widths[e[0]], pad)

    sizes = {
        (k, id(e[1])): mark_pixels(pages[e[0]], at(e), colour_of(k))
        for k, g in groups.items()
        for e in g
    }
    picked = examples(groups, lambda k, e: sizes[(k, id(e[1]))], args.per_group)
    for n, (key, ex) in enumerate(sorted(picked.items()), 1):
        folder = args.out / f"group{n}"
        folder.mkdir(parents=True, exist_ok=True)
        for i, e in enumerate(ex, 1):
            pages[e[0]].crop(at(e, PAD)).save(folder / f"p{e[0]}_{i}.png")
        got_sizes = sorted(sizes[(key, id(e[1]))] for e in groups[key])
        spread = f"{got_sizes[0]}-{got_sizes[len(got_sizes) // 2]}-{got_sizes[-1]}"
        print(f"group{n}: {key} | {len(groups[key])} cells | mark pixels min-median-max {spread}")
        print(f"  pictures (smallest to largest mark): {folder}")
        line(queued.get(key))


def line(entry: Any) -> None:
    if entry is None:
        print("  not queued yet: run ops.backfill_reader_entries --write first")
    elif entry.level is not None:
        print(f"  confirmed {entry.level} by {entry.confirmed_by}")
    else:
        levels = "|".join(LEVELS)
        print(
            f"  uv run python -m ops.confirm_legend confirm {entry.entry_id} <{levels}> --reviewer NAME"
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
