"""Grid cells to appetite row drafts and confirm-queue entries (ADR 0055, P4b B4; wired by B6). Pure.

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

B6 (`apply_grid`): a section with a class in a grid is a GRID SECTION. Its grid classes' section rows
are dropped, its cells give the rows, its column headers are queued, and its own printed line (the
joined header string) is not queued unless a non-grid section of the page printed the same line.

B8, the key's completeness guard: a hit is unknown (`key_looks_incomplete`) when the key looks to
miss a wording a cell's mark could belong to: a drawn-mark cell when the document's drawn key does
(page_key.PageKeys.drawn_incomplete); a token/glyph-mark cell when its page's cells show more
distinct (glyph, colour) signatures, their own colours before any snap, than the key has glyph keys.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from core.chunking import cell_match, grid, page_key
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
from core.chunking.page_key import PageKeys, abbreviation, page_keys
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

EXTRACTOR = "reader"  # reader_ingest re-exports it
LEVEL_SOURCE = "cell"
STATUS_AND_CELL_DISAGREE = "status_and_cell_disagree"
ROWS_NO_CODE = "rows_no_code"
GRID_SECTION_LINE_IGNORED = "grid_section_line_ignored"
KEY_INCOMPLETE = "key_looks_incomplete"  # B8
_NOT_IN_GRID = frozenset({LABEL_NOT_PLACED, LABEL_FOUND_TWICE, NO_COLUMNS})
# every reason a cell in a grid can be unknown for: in the run's counts even at zero (invariant 17)
UNKNOWN_REASONS = tuple(
    dict.fromkeys(
        r
        for r in grid.REASONS + cell_match.REASONS + (KEY_INCOMPLETE,)
        if r not in _NOT_IN_GRID | {OK, EMPTY}
    )
)
_RUN_KEYS = {"cells": "cells", "cells_empty": "cells_empty", "cells_with_wording": "cell_hits",
             "near_miss": "near_miss", STATUS_AND_CELL_DISAGREE: STATUS_AND_CELL_DISAGREE,
             "rows_written": "rows_written", ROWS_NO_CODE: ROWS_NO_CODE}  # fmt: skip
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


def _token_form(text: str) -> tuple[str, str | None]:
    """(the mark's symbol, its glyph): an abbreviation by its letters ("N/A" -> "NA", A1), else as
    printed."""
    letters = abbreviation(text)
    return (letters, letters) if letters else (text.strip(), glyph_signature(text, None).glyph)


def _token_marks(page: Page, keys: PageKeys, taken: set[BBox]) -> list[Mark]:
    """Words that ARE a text token of the page's key ("•" is punctuation: glyph_marks misses it), or
    an abbreviation the key prints before a wording ("NA" for "N/A: Not available", A1)."""
    tokens = {k.sig.glyph for k in keys.keys if k.how.startswith("token") and k.sig.glyph}
    return [
        Mark(w.box, w.colour or "", page.number, symbol)
        for w in page.words
        if w.rotation == 0.0
        and w.box not in taken
        and (form := _token_form(w.text))[1] in tokens
        and (symbol := form[0])
    ]


def _holds(outer: BBox, inner: BBox) -> bool:
    return (
        outer.x0 <= inner.x0
        and outer.y0 <= inner.y0
        and inner.x1 <= outer.x1
        and inner.y1 <= outer.y1
    )


def _without_fills(drawn: list[Mark], glyphs: list[Mark]) -> list[Mark]:
    """A drawn shape that wholly holds a glyph or token mark is that mark's cell fill, not a second
    mark (B6, measured: a white token on a coloured fill read as two_marks). Containment only."""
    return [m for m in drawn if m.symbol or not any(_holds(m.box, g.box) for g in glyphs)]


def _sig(s: Signature) -> str:
    return f"{s.glyph or ''}|{s.colour or ''}|{'' if s.ink is None else f'{s.ink:.3f}'}"


def _evidence(m: CellMatch) -> tuple[tuple[str, str], ...]:
    sig = (("cell_signature", _sig(m.measured)),) if m.measured else ()
    ink = m.ink_distance
    return sig + ((("cell_ink_distance", f"{ink:.3f}"),) if ink is not None else ())


def _glyph_incomplete(cells: Sequence[GridCell], keys: PageKeys) -> bool:
    """B8, per page: more distinct (glyph, colour) signatures among the cells' token/glyph marks, as
    printed (before any colour snap: a missed wording's shade could snap to a key's), than glyph keys."""
    sigs = {
        glyph_signature(c.mark.symbol, c.mark.colour or None)
        for c in cells
        if c.reason == OK and c.mark is not None and c.mark.symbol
    }
    return len(sigs) > sum(1 for k in keys.keys if k.sig.glyph is not None)


def _meaning(
    c: GridCell, image: PageImage | None, keys: PageKeys, cfg: CellConfig, glyph_off: bool
) -> CellMeaning:
    if c.reason != OK or c.mark is None:
        return CellMeaning(c.label, c.header, None, c.reason, False, ())
    got = match_cell(image, c.mark, keys, cfg.band, cfg.near_edge)
    off = glyph_off if c.mark.symbol else keys.drawn_incomplete
    if off and got.wording is not None:
        got = replace(got, wording=None, reason=KEY_INCOMPLETE)
    return CellMeaning(c.label, c.header, got.wording, got.reason, got.near_miss, _evidence(got))


def read_cells(
    page: Page,
    image: PageImage | None,
    classes: Sequence[str],
    key: Sequence[str] | PageKeys,
    cfg: CellConfig,
) -> tuple[CellMeaning, ...]:
    """Each verified class's cells on this page, with the key wording each one's mark matched.
    `key`: the document's keys (rule C, page_key.document_keys), or wordings to measure on this page
    alone."""
    keys = key if isinstance(key, PageKeys) else page_keys(page, image, key)
    drawn = group_marks(page) + glyph_marks(page)
    tokens = _token_marks(page, keys, {m.box for m in drawn})
    marks = _without_fills(drawn, [m for m in drawn if m.symbol] + tokens) + tokens
    cells = grid_cells(page, place_labels(page, classes, cfg.wrap), marks)
    off = _glyph_incomplete(cells, keys)
    return tuple(_meaning(c, image, keys, cfg, off) for c in cells)


def page_counts(
    cells: Mapping[int, Sequence[CellMeaning]], keys: PageKeys | None
) -> dict[str, int]:
    """The run's per-document grid counts, every one present at zero: the pages read as a grid, and
    each reason a legend wording got no document key for (rule C: a conflict is counted)."""
    out = {"grid_pages": len(cells)}
    out |= dict.fromkeys((f"grid_key_refused_{r}" for r in page_key.REASONS), 0)
    for reason in keys.refused.values() if keys else ():
        out[f"grid_key_refused_{reason}"] += 1
    return out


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


def in_grid(cells: Sequence[CellMeaning]) -> bool:
    """Some class of these was placed in a table block that holds marks."""
    return any(c.reason not in _NOT_IN_GRID for c in cells)


@dataclass(frozen=True)
class GridSection:
    """One verified reader section, as the grid step sees it."""

    page: int
    classes: tuple[tuple[str, str | None], ...]  # (verified label, status verified in its row)
    line: str | None  # the section's verified printed line
    rows: tuple[SectionRow, ...]


@dataclass(frozen=True)
class GridOut:
    rows: tuple[tuple[SectionRow, ...], ...]  # per section: the section rows kept
    drafts: tuple[tuple[AppetiteDraft, ...], ...]  # per section: its cells' rows
    lobs: tuple[LegendCandidate, ...]  # the column headers, for the confirm queue
    unqueued: frozenset[tuple[int, str]]  # (page, line): a grid section's line, not queued
    counts: dict[str, int]


def run_counts(drafts: Sequence[GridDrafts]) -> dict[str, int]:
    """The run's grid counts, every one present at zero: `grid_` + rows_from_cells' names."""
    out = dict.fromkeys((f"grid_{k}" for k in _RUN_KEYS.values()), 0) | {"grid_unknown": 0}
    out |= dict.fromkeys((f"grid_unknown_{r}" for r in UNKNOWN_REASONS), 0)
    for d in drafts:
        for k, v in d.counts.items():
            if k.startswith("unknown:"):
                out["grid_unknown"] += v
                name = f"grid_unknown_{k.removeprefix('unknown:')}"
                out[name] = out.get(name, 0) + v
            elif k in _RUN_KEYS:
                out[f"grid_{_RUN_KEYS[k]}"] += v
    return out


@dataclass(frozen=True)
class _Given:
    table: dict[Key, LevelRow]
    codes: Codes
    version: str


def _one(s: GridSection, cells: Sequence[CellMeaning], g: _Given) -> GridDrafts | None:
    """The section's cells' rows; None when none of its classes is in a grid."""
    labels = {label for label, _ in s.classes}
    mine = [c for c in cells if c.label in labels and c.reason not in _NOT_IN_GRID]
    if not mine:
        return None
    return rows_from_cells(mine, g.table, g.codes, s.page, GridContext(dict(s.classes), g.version))


def apply_grid(
    secs: Sequence[GridSection],
    cells: Mapping[int, Sequence[CellMeaning]],
    table: dict[Key, LevelRow],
    codes: Codes,
    version: str,
) -> GridOut:
    """Pure. Each section's kept section rows and cell rows, the header candidates, the lines no
    longer queued, and the run's grid counts. `cells`: page -> every verified class's cells there."""
    rows: list[tuple[SectionRow, ...]] = []
    drafts: list[tuple[AppetiteDraft, ...]] = []
    done: list[GridDrafts] = []
    grid_lines: set[tuple[int, str | None]] = set()
    other_lines: set[tuple[int, str | None]] = set()
    dropped = 0
    for s in secs:
        got = _one(s, cells.get(s.page, ()), _Given(table, codes, version))
        if got is None:
            other_lines.add((s.page, s.line))
            rows.append(s.rows)
            drafts.append(())
            continue
        grid_lines.add((s.page, s.line))
        kept, n = section_rows_off_grid(s.rows, cells[s.page])
        rows.append(kept)
        drafts.append(got.rows)
        done.append(got)
        dropped += n
    unqueued = frozenset((p, line) for p, line in grid_lines - other_lines if line is not None)
    counts = run_counts(done) | {
        "grid_section_rows_dropped": dropped,
        GRID_SECTION_LINE_IGNORED: sum(1 for x in grid_lines if x[1] is not None),
    }
    lobs = tuple(dict.fromkeys(c for d in done for c in d.lobs))
    return GridOut(tuple(rows), tuple(drafts), lobs, unqueued, counts)


def queue(legend: Sequence[LegendCandidate], out: GridOut) -> tuple[LegendCandidate, ...]:
    """The confirm queue's candidates: a grid section's line out, its column headers in (once)."""
    kept = tuple(c for c in legend if not (c.kind == "lob" and (c.page, c.wording) in out.unqueued))
    return kept + tuple(c for c in out.lobs if c not in kept)
