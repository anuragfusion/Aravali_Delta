"""Grid cells to appetite row drafts and confirm-queue entries (ADR 0055, P4b B4). Pure; not wired.

A class placed in a grid (grid.place_labels: printed once, as whole runs) takes, per mark column:
- its LINE from the column header, the text-layer words above the column, never the section's
  line_of_business (owner: the joined header string must not be used). A header is written as a row
  only under the code(s) a named human confirmed for that header wording on THIS document, one row
  per code; no code is counted `rows_no_code`, never guessed. Each header is a `lob` candidate.
- its LEVEL only from a confirmed legend entry for the matched wording (confirmed_levels.level_table,
  ADR 0054); none gives `unknown` with a review reason. A printed status verified in the class's own
  row that disagrees with the cell gives `unknown` (`status_and_cell_disagree`).
- an empty cell (a printed "NA" with no mark is one) makes no row; every other unknown cell makes no
  row and is counted by its reason; near misses are counted (owner rulings 3 and 4).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.chunking.cell_match import CellMatch, match_cell
from core.chunking.grid import (
    EMPTY,
    LABEL_FOUND_TWICE,
    LABEL_NOT_PLACED,
    NO_COLUMNS,
    OK,
    GridCell,
    grid_cells,
    place_labels,
)
from core.chunking.marks import glyph_marks, group_marks
from core.chunking.page_key import PageKeys, page_keys
from core.chunking.render import PageImage
from core.chunking.signature import Signature, glyph_signature
from core.config.settings import WrapGeometry
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.level_words import Key, LevelChoice, LevelRow, resolve_level
from core.enrichment.sections_rows import SectionRow
from core.enrichment.wording import UNKNOWN_CONFIDENCE, norm
from core.models.appetite import AppetiteDraft
from core.models.blocks import BBox, Page
from core.models.tables import Mark

EXTRACTOR = "reader"  # reader_ingest.EXTRACTOR; not imported, reader_ingest will import this (B6)
LEVEL_SOURCE = "cell"
STATUS_AND_CELL_DISAGREE = "status_and_cell_disagree"
ROWS_NO_CODE = "rows_no_code"
GRID_SECTION_LINE_IGNORED = "grid_section_line_ignored"
_NOT_IN_GRID = frozenset({LABEL_NOT_PLACED, LABEL_FOUND_TWICE, NO_COLUMNS})
Codes = Mapping[tuple[int, str], tuple[str, ...]]  # (page, printed header) -> confirmed codes
Prov = tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class CellConfig:
    band: float | None  # Settings.swatch_ink_band
    near_edge: float  # Settings.swatch_ink_near_edge
    wrap: WrapGeometry | None  # Settings.label_wrap


@dataclass(frozen=True)
class CellMeaning:
    label: str
    header: str | None
    wording: str | None  # the key wording the mark matched; None: no row
    reason: str  # the grid reason, or the cell_match reason for a cell with one mark
    near_miss: bool
    evidence: tuple[tuple[str, str], ...]  # the measured signature and ink distance, when measured


@dataclass(frozen=True)
class GridContext:
    statuses: Mapping[str, str | None]  # label -> printed status verified in its own row, or None
    version: str  # the run's reader_version


@dataclass(frozen=True)
class GridDrafts:
    rows: tuple[AppetiteDraft, ...]
    lobs: tuple[LegendCandidate, ...]  # one per printed column header, for the confirm queue
    counts: Mapping[str, int]


def _token_marks(page: Page, keys: PageKeys, taken: set[BBox]) -> list[Mark]:
    """Words that ARE a text token of the page's key ("•" is punctuation: glyph_marks misses it)."""
    tokens = {k.sig.glyph for k in keys.keys if k.how.startswith("token") and k.sig.glyph}
    return [
        Mark(w.box, w.colour or "", page.number, w.text.strip())
        for w in page.words
        if w.rotation == 0.0
        and w.box not in taken
        and glyph_signature(w.text, None).glyph in tokens
    ]


def _sig(s: Signature) -> str:
    return f"{s.glyph or ''}|{s.colour or ''}|{'' if s.ink is None else f'{s.ink:.3f}'}"


def _evidence(m: CellMatch) -> tuple[tuple[str, str], ...]:
    sig = (("cell_signature", _sig(m.measured)),) if m.measured else ()
    ink = m.ink_distance
    return sig + ((("cell_ink_distance", f"{ink:.3f}"),) if ink is not None else ())


def _meaning(c: GridCell, image: PageImage | None, keys: PageKeys, cfg: CellConfig) -> CellMeaning:
    if c.reason != OK or c.mark is None:
        return CellMeaning(c.label, c.header, None, c.reason, False, ())
    got = match_cell(image, c.mark, keys, cfg.band, cfg.near_edge)
    return CellMeaning(c.label, c.header, got.wording, got.reason, got.near_miss, _evidence(got))


def read_cells(
    page: Page,
    image: PageImage | None,
    classes: Sequence[str],
    wordings: Sequence[str],
    cfg: CellConfig,
) -> tuple[CellMeaning, ...]:
    """Each verified class's cells on this page, with the key wording each one's mark matched."""
    keys = page_keys(page, image, wordings)
    drawn = group_marks(page) + glyph_marks(page)
    marks = drawn + _token_marks(page, keys, {m.box for m in drawn})
    cells = grid_cells(page, place_labels(page, classes, cfg.wrap), marks)
    return tuple(_meaning(c, image, keys, cfg) for c in cells)


def section_rows_off_grid(
    rows: Sequence[SectionRow], cells: Sequence[CellMeaning]
) -> tuple[tuple[SectionRow, ...], int]:
    """The section rows to keep, and how many were dropped: a class placed in a grid takes its line
    from its column headers, never from its section's printed line."""
    grid = {c.label for c in cells if c.reason not in _NOT_IN_GRID}
    kept = tuple(r for r in rows if r.lob_source != "section" or r.draft.class_label not in grid)
    return kept, len(rows) - len(kept)


@dataclass(frozen=True)
class _Gate:
    table: dict[Key, LevelRow]
    codes: Codes
    page_no: int
    ctx: GridContext


def _agrees(status: str, wording: str, cell: LevelChoice, table: dict[Key, LevelRow]) -> bool:
    if norm(status) == norm(wording):
        return True
    own = resolve_level(None, None, status, table)
    return own.source != "none" and cell.source != "none" and own.level == cell.level


def _level(c: CellMeaning, wording: str, g: _Gate) -> LevelChoice:
    """Only a confirmed entry's level (the table holds nothing else); a disagreeing status: unknown."""
    choice = resolve_level(None, None, wording, g.table)
    status = g.ctx.statuses.get(c.label)
    if status is not None and not _agrees(status, wording, choice, g.table):
        return LevelChoice("unknown", None, STATUS_AND_CELL_DISAGREE, "none")
    return choice


def _prov(c: CellMeaning, wording: str, choice: LevelChoice, g: _Gate) -> Prov:
    known = choice.source != "none"
    prov: Prov = (
        ("extractor", EXTRACTOR), ("reader_version", g.ctx.version),
        ("level_source", LEVEL_SOURCE if known else None),
        ("review_reason", choice.review_reason), ("lob_text", c.header),
    ) + ((("level_evidence", choice.evidence),) if choice.evidence else ())  # fmt: skip
    near: Prov = (("cell_near_miss", "true"),) if c.near_miss else ()
    return prov + (("grid", "true"), ("cell_wording", wording)) + c.evidence + near


def _cell_rows(c: CellMeaning, g: _Gate, n: Counter[str]) -> list[AppetiteDraft]:
    if c.reason == EMPTY:
        n["cells_empty"] += 1
        return []
    n["near_miss"] += c.near_miss
    if c.wording is None or c.header is None:
        n[f"unknown:{c.reason}"] += 1
        return []
    n["cells_with_wording"] += 1
    choice = _level(c, c.wording, g)
    n[STATUS_AND_CELL_DISAGREE] += choice.review_reason == STATUS_AND_CELL_DISAGREE
    found = g.codes.get((g.page_no, c.header), ())
    n[ROWS_NO_CODE] += not found
    conf = UNKNOWN_CONFIDENCE if choice.confidence is None else choice.confidence
    prov = _prov(c, c.wording, choice, g)
    return [
        AppetiteDraft(code, c.label, choice.level, c.wording, conf, c.label, g.page_no, reader=prov)
        for code in found
    ]


def rows_from_cells(
    cells: Sequence[CellMeaning],
    table: dict[Key, LevelRow],
    codes: Codes,
    page_no: int,
    ctx: GridContext,
) -> GridDrafts:
    """One draft per confirmed code of each cell's header, for each cell with a key wording."""
    g = _Gate(table, codes, page_no, ctx)
    n: Counter[str] = Counter(
        dict.fromkeys(("cells_empty", "cells_with_wording", ROWS_NO_CODE, "near_miss"), 0)
    )
    n[STATUS_AND_CELL_DISAGREE] = 0
    rows = [d for c in cells for d in _cell_rows(c, g, n)]
    n["cells"], n["rows_written"] = len(cells), len(rows)
    heads = dict.fromkeys(c.header for c in cells if c.header)
    lobs = tuple(LegendCandidate(page_no, "lob", None, False, h, h) for h in heads)
    return GridDrafts(tuple(rows), lobs, dict(n))
