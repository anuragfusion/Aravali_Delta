"""The tables reader's document step (ADR 0058, T3): every page's checked cells, in the shape the grid
step already turns into rows and header candidates (`grid_rows.apply_grid`).

CONTRACT (fixed before T2-T4 were built in parallel; change only with the T2/T4 owners):
- `table_cells(doc, readings, secs, legend, images, cfg) -> TableCells`: replaces the mark search
  (`reader_ingest._grid_cells`) when `Settings.reader_tables_enabled` is on. `readings`: page -> the
  stored/new `tables` reply (None: unread). Keys come from `page_key.document_keys` over the key pages
  (rule C) and `table_cells.text_keys`; each page with a reading is checked by `table_cells.check_page`.
- `pages_to_render(doc, readings, secs, legend) -> list[int]`: the pages whose image the point check
  needs (a mark cell, or a key page with a drawn swatch). Rendering is not a model call.
- `table_counts(cells) -> dict[str, int]`: the run's counts for this step, every key prefixed "table_".
Pure: no IO, no model.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from core.chunking import page_key
from core.chunking.page_key import PageKeys
from core.chunking.render import PageImage
from core.chunking.tables_schema import TablesReading
from core.enrichment import table_cells as tc
from core.enrichment.grid_rows import CellConfig, CellMeaning, GridSection
from core.enrichment.legend_candidates import LegendCandidate
from core.models.blocks import Page, ParsedDocument


@dataclass(frozen=True)
class TableCells:
    cells: Mapping[int, tuple[CellMeaning, ...]] = field(default_factory=dict)  # page -> its cells
    keys: PageKeys = field(default_factory=PageKeys)  # the document's measured keys (rule C)


def _labels(secs: Sequence[GridSection]) -> dict[int, list[str]]:
    """Page -> its verified classes, once each, in reading order (as reader_ingest._labels)."""
    out: dict[int, list[str]] = {}
    for s in secs:
        out.setdefault(s.page, []).extend(label for label, _ in s.classes)
    return {n: list(dict.fromkeys(labels)) for n, labels in out.items() if labels}


def _keyed(legend: Sequence[LegendCandidate]) -> list[LegendCandidate]:
    return [c for c in legend if c.kind == "legend"]  # rule C: the legend reader's key entries only


def _key_pages(
    doc: ParsedDocument, labels: Mapping[int, object], legend: Sequence[LegendCandidate]
) -> list[Page]:
    """Where the key may be printed: every page with a verified class, every page the key was
    verified on (as reader_ingest._key_pages)."""
    want = set(labels) | {c.page for c in _keyed(legend)}
    return [p for p in doc.pages if p.number in want]


def _wordings(legend: Sequence[LegendCandidate]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(c.wording for c in _keyed(legend)))


def table_cells(  # noqa: PLR0913  # the document, its replies, sections, legend, images, config
    doc: ParsedDocument,
    readings: Mapping[int, TablesReading | None],
    secs: Sequence[GridSection],
    legend: Sequence[LegendCandidate],
    images: Mapping[int, PageImage | None],
    cfg: CellConfig,
) -> TableCells:
    """Each read page with a verified class, checked at the points its reply names, against the
    document's keys. A page with no reply, or no verified class, gives no cells (nothing to check)."""
    labels = _labels(secs)
    if not labels:
        return TableCells()
    keyed = _key_pages(doc, labels, legend)
    keys = page_key.document_keys([(p, images.get(p.number)) for p in keyed], _wordings(legend))
    text = tc.text_keys(keyed, _keyed(legend))
    cells = {
        p.number: tc.check_page(p, images.get(p.number), got, labels[p.number], keys, text, cfg)
        for p in doc.pages
        if p.number in labels and (got := readings.get(p.number)) is not None
    }
    return TableCells(cells, keys)


def _has_mark(r: TablesReading) -> bool:
    return any(c.mark is not None for t in r.tables for row in t.rows for c in row.cells)


def pages_to_render(
    doc: ParsedDocument,
    readings: Mapping[int, TablesReading | None],
    secs: Sequence[GridSection],
    legend: Sequence[LegendCandidate],
) -> list[int]:
    """A page with a verified class whose reply names a mark cell, and, when there is one, each key
    page whose drawn swatch cannot be measured without its render. Over-rendering costs no model call.
    ponytail: a mark cell counts per page, not per verified row; a stray row only renders one page."""
    labels = _labels(secs)
    marks = [n for n in labels if (r := readings.get(n)) is not None and _has_mark(r)]
    if not marks:
        return []
    words = _wordings(legend)
    drawn = [
        p.number
        for p in _key_pages(doc, labels, legend)
        if page_key.UNMEASURED in page_key.page_keys(p, None, words).refused.values()
    ]
    return sorted(set(marks + drawn))


def table_counts(cells: Mapping[int, Sequence[CellMeaning]]) -> dict[str, int]:
    """The step's counts: every cell, the hits (a key wording), the unknowns and each one's reason."""
    flat = [c for got in cells.values() for c in got]
    unknown = Counter(c.reason for c in flat if c.wording is None)
    out = {"table_cells": len(flat), "table_cell_hits": len(flat) - unknown.total()}
    out["table_unknown"] = unknown.total()
    return out | {f"table_unknown_{r}": n for r, n in sorted(unknown.items())}
