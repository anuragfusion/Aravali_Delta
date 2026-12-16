"""Where each verified class's cells are on a grid page, and which column header each sits under
(ADR 0055, P4b B3). Pure: the page's text layer and the marks the caller found; no model, no image.

- A label is PLACED when the text layer prints it exactly once as whole runs: one run, or (with wrap
  geometry) runs stacked in one column by label_wrap's rule. Printed twice, or only inside a longer run,
  it is not placed. This is the locality owner ruling 1 asks for when verification moves to page text.
- Placed labels are grouped into label columns (left edges within the labels' median height) and each
  column into TABLE BLOCKS: a text line over the mark columns with no mark on it, between two labels,
  starts a new block (two stacked tables), and each block reads its own headers.
- A label's row band runs to the midpoints with its neighbouring placed labels; the mark must ALSO lie
  within the label's box plus or minus half the block's mark-row pitch, measured on the page.
- Columns are the block's mark x-centres clustered within half the median mark width. A column's header
  is the text-layer words above the block whose span holds the column centre (and no other column's),
  walked upward while the lines touch; or a rotated run (headers.match_rotated). Never model text.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import reduce
from itertools import pairwise
from statistics import mean, median

from core.chunking.headers import match_rotated, rotated_runs
from core.chunking.marks import cluster_1d
from core.chunking.vision import norm
from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import wrapped_occurrences
from core.models.blocks import BBox, Page, Word
from core.models.tables import Mark

OK = "ok"
EMPTY = "empty"  # no mark in the cell: no row later
TWO_MARKS = "two_marks"
OUTSIDE_BAND = "outside_band"  # in the row band, but farther than half the pitch from the label
NO_HEADER = "no_header"
NO_COLUMNS = "no_columns"  # the label's table block holds no mark
LABEL_NOT_PLACED = "label_not_placed"
LABEL_FOUND_TWICE = "label_found_twice"
REASONS = (
    OK,
    EMPTY,
    TWO_MARKS,
    OUTSIDE_BAND,
    NO_HEADER,
    NO_COLUMNS,
    LABEL_NOT_PLACED,
    LABEL_FOUND_TWICE,
)


@dataclass(frozen=True)
class GridCell:
    label: str
    header: str | None
    mark: Mark | None  # the one mark in the cell's band (ok, outside_band, no_header), else None
    reason: str  # one of REASONS


@dataclass(frozen=True)
class Placement:
    boxes: Mapping[str, BBox] = field(default_factory=dict)  # label -> where it is printed
    refused: Mapping[str, str] = field(default_factory=dict)  # label -> why it is not placed


@dataclass(frozen=True)
class _Block:
    labels: tuple[tuple[str, BBox], ...]  # top to bottom
    x0: float  # its marks lie right of its labels
    x1: float  # and left of the next label column
    floor: float  # its headers lie below the previous block's last label


def _plain(page: Page) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0]


def occurrences(page: Page, label: str, wrap: WrapGeometry | None) -> list[BBox]:
    """Every place `label` is printed as whole runs (place_labels keeps it only when once)."""
    want = norm(label)
    if not want:
        return []
    words = _plain(page)
    if wrap is None:
        return [w.box for w in words if norm(w.text) == want]
    text = {w.box: w.text for w in words}
    trails = wrapped_occurrences(page, label, wrap)
    whole = [t for t in trails if norm(" ".join(text[b] for b in t)) == want]
    return [reduce(BBox.union, t) for t in whole]


def place_labels(page: Page, labels: Sequence[str], wrap: WrapGeometry | None) -> Placement:
    """Where each label is printed, when it is printed exactly once as whole runs."""
    boxes: dict[str, BBox] = {}
    refused: dict[str, str] = {}
    for label in dict.fromkeys(labels):
        found = occurrences(page, label, wrap)
        if len(found) == 1:
            boxes[label] = found[0]
        else:
            refused[label] = LABEL_FOUND_TWICE if found else LABEL_NOT_PLACED
    return Placement(boxes, refused)


def _in_x(m: Mark, x0: float, x1: float) -> bool:
    return x0 < m.box.cx < x1


def _breaks(words: list[Word], a: BBox, b: BBox, marks: list[Mark]) -> bool:
    """A text line between two labels, over the mark columns, with no mark on it: a new table."""
    if not marks:
        return False
    mx0, mx1 = min(m.box.x0 for m in marks), max(m.box.x1 for m in marks)
    return any(
        a.y1 <= w.box.y0
        and w.box.y1 <= b.y0
        and w.box.x1 > mx0
        and w.box.x0 < mx1
        and not any(w.box.y0 <= m.box.cy <= w.box.y1 for m in marks)
        for w in words
    )


def _split(
    page: Page, column: list[tuple[str, BBox]], x1: float, marks: list[Mark]
) -> list[_Block]:
    column = sorted(column, key=lambda lb: lb[1].y0)
    x0 = max(b.x1 for _, b in column)
    mine = [m for m in marks if _in_x(m, x0, x1)]
    words = [w for w in _plain(page) if w.box not in {m.box for m in marks}]
    groups = [[column[0]]]
    for prev, nxt in pairwise(column):
        if _breaks(words, prev[1], nxt[1], mine):
            groups.append([])
        groups[-1].append(nxt)
    floors = [0.0] + [g[-1][1].y1 for g in groups[:-1]]
    return [_Block(tuple(g), x0, x1, f) for g, f in zip(groups, floors, strict=True)]


def _blocks(page: Page, boxes: Mapping[str, BBox], marks: list[Mark]) -> list[_Block]:
    items = list(boxes.items())
    if not items:
        return []
    height = median(b.h for _, b in items)
    columns = [[items[i] for i in g] for g in cluster_1d([b.x0 for _, b in items], height)]
    lefts = [min(b.x0 for _, b in c) for c in columns]  # cluster_1d returns them left to right
    rights = [*lefts[1:], float("inf")]
    return [
        blk for c, x1 in zip(columns, rights, strict=True) for blk in _split(page, c, x1, marks)
    ]


def _pitch(marks: list[Mark]) -> float:
    """The median distance between the mark rows (0 with fewer than two rows: the label box only)."""
    if len(marks) < 2:
        return 0.0
    cys = [m.box.cy for m in marks]
    rows = sorted(
        mean(cys[i] for i in g) for g in cluster_1d(cys, median(m.box.h for m in marks) / 2)
    )
    return median(b - a for a, b in pairwise(rows)) if len(rows) > 1 else 0.0


def _horizontal(
    words: list[Word], cx: float, others: list[float], top: float, floor: float
) -> str | None:
    above = [
        w for w in words if floor <= w.box.y0 and w.box.y1 <= top and w.box.x0 <= cx <= w.box.x1
    ]
    lines: list[Word] = []
    for w in sorted(above, key=lambda w: -w.box.y1):
        if any(w.box.x0 <= o <= w.box.x1 for o in others):
            break  # spans another column too: a title, not this column's header
        if lines and lines[-1].box.y0 - w.box.y1 > w.box.h:
            break  # a line apart: no longer the same header
        lines.append(w)
    return " ".join(w.text for w in reversed(lines)) or None


def _headers(
    page: Page, blk: _Block, cols: list[float], top: float, marks: list[Mark]
) -> list[str | None]:
    """Each column's header: a rotated run starting above it, else the horizontal words above it."""
    rotated: dict[int, str] = {}
    if len(cols) > 1:
        spacing = median(b - a for a, b in pairwise(cols))
        got, _ = match_rotated(rotated_runs(list(page.words)), cols, top, spacing)
        rotated = {i: r.text for i, r in got.items() if r.start_y >= blk.floor}
    words = [w for w in _plain(page) if w.box not in {m.box for m in marks}]
    return [
        rotated.get(i) or _horizontal(words, cx, cols[:i] + cols[i + 1 :], top, blk.floor)
        for i, cx in enumerate(cols)
    ]


def _cell(
    label: str, box: BBox, band: tuple[float, float], half: float, col: list[Mark]
) -> GridCell:
    inside = [m for m in col if band[0] <= m.box.cy < band[1]]
    if not inside:
        return GridCell(label, None, None, EMPTY)
    if len(inside) > 1:
        return GridCell(label, None, None, TWO_MARKS)
    m = inside[0]
    near = box.y0 - half <= m.box.cy <= box.y1 + half
    return GridCell(label, None, m, OK if near else OUTSIDE_BAND)


def _bands(blk: _Block, half: float) -> list[tuple[float, float]]:
    boxes = [b for _, b in blk.labels]
    mids = [(a.y1 + b.y0) / 2 for a, b in pairwise(boxes)]
    return list(zip([boxes[0].y0 - half, *mids], [*mids, boxes[-1].y1 + half], strict=True))


def _block_cells(page: Page, blk: _Block, marks: list[Mark]) -> list[GridCell]:
    mine = [m for m in marks if _in_x(m, blk.x0, blk.x1)]
    top, bottom = blk.labels[0][1].y0, blk.labels[-1][1].y1
    half = _pitch([m for m in mine if top <= m.box.cy <= bottom]) / 2
    mine = [m for m in mine if top - half <= m.box.cy <= bottom + half]
    if not mine:
        return [GridCell(label, None, None, NO_COLUMNS) for label, _ in blk.labels]
    groups = cluster_1d([m.box.cx for m in mine], median(m.box.w for m in mine) / 2)
    cols = [mean(mine[i].box.cx for i in g) for g in groups]
    heads = _headers(page, blk, cols, min(top, *(m.box.y0 for m in mine)), marks)
    cells = []
    for (label, box), band in zip(blk.labels, _bands(blk, half), strict=True):
        for g, head in zip(groups, heads, strict=True):
            c = _cell(label, box, band, half, [mine[i] for i in g])
            reason = NO_HEADER if head is None and c.reason == OK else c.reason
            cells.append(GridCell(label, head, c.mark, reason))
    return cells


def grid_cells(page: Page, placed: Placement, marks: Sequence[Mark]) -> tuple[GridCell, ...]:
    """One cell per placed label and mark column of its table block; one per label not placed."""
    cells = [GridCell(label, None, None, why) for label, why in placed.refused.items()]
    for blk in _blocks(page, placed.boxes, list(marks)):
        cells += _block_cells(page, blk, list(marks))
    return tuple(cells)
