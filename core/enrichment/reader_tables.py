"""The tables half's step in the reader run (ADR 0058, T4): its checked cells, in the shape the mark search
(`reader_ingest._grid_cells`) gives, so `apply_grid` turns either into rows the same way.

Only called when `ReadConfig.tables` is on. No model call here: the replies are already read or loaded
(`read_document.read_missing_tables`); the pages the point check needs are rendered, which is not a
model call. An unread page's reading is None (never an empty reading) and is counted.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.chunking.page_key import PageKeys
from core.chunking.read_page import PageRead
from core.chunking.render import PageImage
from core.enrichment import table_reader
from core.enrichment.grid_rows import CellMeaning, GridSection
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.read_document import ReadConfig
from core.models.blocks import Page, ParsedDocument

Cells = dict[int, tuple[CellMeaning, ...]]


@dataclass(frozen=True)
class Pngs:
    got: Mapping[int, bytes]  # the pages rendered for the model
    asked: frozenset[int]  # the pages already asked of the renderer
    render: Callable[[list[int]], Awaitable[Mapping[int, bytes]]]


def image(png: bytes | None, page: Page) -> PageImage | None:
    return None if png is None else PageImage.from_png(png, page.width)


async def table_cells_for(  # noqa: PLR0913  # the document, its replies, sections, legend, config, images
    doc: ParsedDocument,
    tabs: Mapping[int, PageRead[Any]],
    secs: Sequence[GridSection],
    legend: Sequence[LegendCandidate],
    cfg: ReadConfig,
    pngs: Pngs,
) -> tuple[Cells, PageKeys | None, dict[str, int]]:
    """(cells by page, the document's keys, this step's counts). No cell config: no grid step at all,
    as the mark search (ADR 0055 B6)."""
    readings = {n: r.reading for n, r in tabs.items()}
    unread = {"tables_pages_unread": sum(r is None for r in readings.values())}
    if cfg.cells is None:
        return {}, None, unread
    want = table_reader.pages_to_render(doc, readings, secs, legend)
    need = [n for n in dict.fromkeys(want) if n not in pngs.asked]
    got = {**pngs.got, **(await pngs.render(need) if need else {})}
    images = {p.number: image(got.get(p.number), p) for p in doc.pages if p.number in got}
    found = table_reader.table_cells(doc, readings, secs, legend, images, cfg.cells)
    cells = dict(found.cells)
    return cells, found.keys, table_reader.table_counts(cells) | unread
