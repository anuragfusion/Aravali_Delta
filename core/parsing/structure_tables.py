"""PROTOTYPE (combined reading trial, plan 2026-12-13): the code checks on a table a model read by pointing.

- Each column has an anchor: the median left edge of its cell runs (header left edge when it has fewer
  than three). A cell run nearer another column's anchor is in the wrong column; so is a header nearer
  another anchor (a whole grid shifted by one column).
- Rows run top to bottom and do not overlap (a cell read into the wrong row makes two rows overlap).
- A cell the reader says shows a key entry must have a mark drawn inside it (row band x column band),
  and every cell of one key entry must show the same drawing; two entries drawn alike prove nothing.
  A cell read as blank with a drawing in it rejects its row: the reader missed something.
- A scale's end labels must sit over its first and last columns.
Pure: no IO, no model."""

from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import median

from core.models.blocks import BBox
from core.parsing.structure_acc import Acc, flows, take
from core.parsing.structure_schema import CellRead, RowRead, ScaleRead, TableRead
from core.parsing.structure_types import Cell, Item, Runs, Scale, Table

ROW_TOL = 2.0  # points two rows may overlap (rules and descenders)
ANCHOR_MIN = 3  # cell runs a column needs before its cells, not its header, place it
MARK_GAP = 4.0  # marks whose centres are this close stand in one column

Band = tuple[float, float]


def _span(boxes: Sequence[BBox]) -> BBox:
    out = boxes[0]
    for b in boxes[1:]:
        out = out.union(b)
    return out


def _header(acc: Acc, ids: Sequence[str]) -> list[BBox]:
    """A header's boxes, only when its runs exist and read as one text (a wrapped header flows)."""
    boxes = acc.boxes(ids) if ids else None
    return boxes if boxes and flows(boxes) else []


def _anchors(acc: Acc, t: TableRead) -> list[float | None]:
    out: list[float | None] = []
    for j, col in enumerate(t.columns):
        xs = [b.x0 for r in t.rows if j < len(r.cells) for b in acc.boxes(r.cells[j].runs) or []]
        head = _header(acc, col.header)
        if len(xs) >= ANCHOR_MIN or (xs and not head):
            out.append(median(xs))
        else:
            out.append(_span(head).x0 if head else None)
    return out


def _centres(acc: Acc, t: TableRead, anchors: list[float | None]) -> list[float | None]:
    """Where a column is, for finding marks: its header's centre, else its anchor."""
    out = []
    for j, col in enumerate(t.columns):
        head = _header(acc, col.header)
        out.append(_span(head).cx if head else anchors[j])
    return out


def _mark_columns(
    acc: Acc, rows: Sequence[tuple[RowRead, BBox]], bands: Sequence[Band]
) -> dict[int, float]:
    """The keyed columns placed by where the marks themselves stand, left to right, when the marks
    form exactly as many columns as the reader keyed (headers turned 45 degrees do not place them)."""
    keyed = sorted({j for r, _ in rows for j, c in enumerate(r.cells) if c.key})
    labels = [b for r, _ in rows for b in acc.boxes(r.label) or []]
    if not keyed or not bands or not labels:
        return {}
    lo, hi, left = bands[0][0], bands[-1][1], max(b.x1 for b in labels)
    xs = sorted(m.box.cx for m in acc.index.marks if lo <= m.box.cy < hi and m.box.cx > left)
    clusters: list[list[float]] = []
    for x in xs:
        if clusters and x - clusters[-1][-1] <= MARK_GAP:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    if len(clusters) != len(keyed):
        return {}
    return {j: median(c) for j, c in zip(keyed, clusters, strict=True)}


def _nearest(x: float, anchors: Sequence[float | None]) -> int | None:
    known = [(abs(x - a), j) for j, a in enumerate(anchors) if a is not None]
    return min(known)[1] if known else None


def _x_band(centres: Sequence[float | None], j: int) -> Band | None:
    c = centres[j]
    if c is None:
        return None
    left = next((centres[i] for i in range(j - 1, -1, -1) if centres[i] is not None), None)
    right = next((centres[i] for i in range(j + 1, len(centres)) if centres[i] is not None), None)
    lo = (left + c) / 2 if left is not None else None
    hi = (c + right) / 2 if right is not None else None
    if lo is None and hi is None:
        return float("-inf"), float("inf")
    lo = lo if lo is not None else c - (hi - c)  # type: ignore[operator]
    hi = hi if hi is not None else c + (c - lo)
    return lo, hi


def _row_box(acc: Acc, row: RowRead) -> BBox | None:
    ids = [*row.label, *(i for c in row.cells for i in c.runs)]
    boxes = acc.boxes(ids)
    return _span(boxes) if boxes else None


def _y_bands(boxes: Sequence[BBox]) -> list[Band]:
    """Each row's band widened halfway to its neighbours, so a mark between label lines is found."""
    out = []
    for i, b in enumerate(boxes):
        lo = (boxes[i - 1].y1 + b.y0) / 2 if i else b.y0 - b.h / 2
        hi = (b.y1 + boxes[i + 1].y0) / 2 if i + 1 < len(boxes) else b.y1 + b.h / 2
        out.append((lo, hi))
    return out


def _marks_in(acc: Acc, xb: Band | None, yb: Band) -> list[str]:
    if xb is None:
        return []
    return sorted(
        m.signature for m in acc.index.marks
        if xb[0] <= m.box.cx < xb[1] and yb[0] <= m.box.cy < yb[1]
    )  # fmt: skip


def _rows_in_order(acc: Acc, name: str, t: TableRead) -> list[tuple[RowRead, BBox]]:
    kept: list[tuple[RowRead, BBox]] = []
    for row in t.rows:
        box = _row_box(acc, row)
        if box is None:
            acc.reject(name, "no such run in a row")
        elif len(row.cells) != len(t.columns):
            acc.reject(name, "row has a different number of cells than columns")
        elif kept and box.y0 < kept[-1][1].y1 - ROW_TOL:
            acc.reject(name, "rows overlap")
        else:
            kept.append((row, box))
    return kept


def _scale(acc: Acc, name: str, sc: ScaleRead | None, anchors: list[float | None]) -> Scale | None:
    if sc is None:
        return None
    ends = [acc.boxes(sc.start), acc.boxes(sc.end)]
    ok = sc.first < sc.last < len(anchors) and all(ends)
    if ok and ends[0] and ends[1]:
        ok = (_nearest(_span(ends[0]).x0, anchors), _nearest(_span(ends[1]).x0, anchors)) == (
            sc.first,
            sc.last,
        )
    if not ok:
        acc.reject("scale", f"{name}: its end labels do not sit over its first and last columns")
        return None
    return Scale(tuple(sc.start), tuple(sc.end), sc.first, sc.last)


def _headers_line_up(acc: Acc, t: TableRead, anchors: list[float | None]) -> bool:
    for j, col in enumerate(t.columns):
        head = _header(acc, col.header)
        if head and anchors[j] is not None and _nearest(_span(head).x0, anchors) != j:
            return False
    return True


def _key_drawings(cells: list[tuple[str, list[str]]]) -> dict[str, str]:
    """key id -> the drawing most of its cells show."""
    seen: dict[str, Counter[str]] = {}
    for k, sigs in cells:
        seen.setdefault(k, Counter())["+".join(sigs)] += 1
    return {k: c.most_common(1)[0][0] for k, c in seen.items()}


def check_table(
    acc: Acc, name: str, t: TableRead, key: Mapping[str, Runs], parent: str | None
) -> tuple[Table, list[Item]] | None:
    """The table's kept rows as items; None when nothing of it can be placed."""
    anchors = _anchors(acc, t)
    if not _headers_line_up(acc, t, anchors):
        acc.reject(name, "headers do not sit over their columns")
        return None
    rows = _rows_in_order(acc, name, t)
    bands = _y_bands([b for _, b in rows])
    centres = _centres(acc, t, anchors)
    for j, x in _mark_columns(acc, rows, bands).items():
        centres[j] = x
    drawn = [
        [_marks_in(acc, _x_band(centres, j), bands[i]) for j in range(len(t.columns))]
        for i in range(len(rows))
    ]
    keyed = [
        (c.key, drawn[i][j])
        for i, (r, _) in enumerate(rows)
        for j, c in enumerate(r.cells)
        if c.key and drawn[i][j]
    ]
    drawing = _key_drawings([(k, s) for k, s in keyed if k is not None])
    clash = {k for k in drawing if list(drawing.values()).count(drawing[k]) > 1}
    if clash:
        acc.reject(name, "two key entries share one drawing")
    items = []
    for i, (row, _) in enumerate(rows):
        item = _row(acc, name, row, (anchors, drawn[i], drawing, clash, key), parent)
        if item is not None:
            items.append(item)
    title = tuple(t.title) if t.title and take(acc, name, t.title) else ()
    headers = tuple(
        tuple(c.header) if c.header and take(acc, name, c.header) else () for c in t.columns
    )
    labels = tuple(tuple(h) for h in t.label_headers if h and take(acc, name, h))
    return Table(name, parent, title, headers, _scale(acc, name, t.scale, anchors), labels), items


Ctx = tuple[list[float | None], list[list[str]], dict[str, str], set[str], Mapping[str, Runs]]


def _cell(acc: Acc, name: str, j: int, c: CellRead, ctx: Ctx) -> Cell | None:
    anchors, drawn, drawing, clash, key = ctx
    boxes = acc.boxes(c.runs) or []
    if any(_nearest(b.x0, anchors) != j for b in boxes):
        acc.reject(name, "cell sits in another column")
        return None
    label = None
    if c.key is not None:
        if c.key not in key or c.key in clash:
            acc.reject(name, "cell names an unknown or unprovable key entry")
            return None
        if not drawn[j] and not c.runs:
            acc.reject(name, "no mark drawn in the cell")
            return None
        if drawn[j] and "+".join(drawn[j]) != drawing.get(c.key):
            acc.reject(name, "drawing differs from the others with this key")
            return None
        label = key[c.key]
    if c.runs and not take(acc, name, c.runs, must_flow=False):
        return None
    return Cell(j, tuple(c.runs), label) if (c.runs or label) else None


def _row(acc: Acc, name: str, row: RowRead, ctx: Ctx, parent: str | None) -> Item | None:
    drawn = ctx[1]
    if any(not c.runs and c.key is None and drawn[j] for j, c in enumerate(row.cells)):
        acc.reject(name, "a drawing in a cell read as blank")
        return None
    groups = [g for g in row.groups if g]  # an empty group says nothing
    groups_used = frozenset(i for g in groups for i in g)
    if not take(acc, name, row.label) or not all(take(acc, name, g, groups_used) for g in groups):
        return None
    cells = [_cell(acc, name, j, c, ctx) for j, c in enumerate(row.cells)]
    return Item("row", name, parent, tuple(row.label), tuple(tuple(g) for g in groups),
                tuple(c for c in cells if c is not None))  # fmt: skip
