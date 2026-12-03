"""Rebuild a symbol-coded matrix from geometry: rows and columns come from where the marks sit,
labels from the text beside and above them. Nothing here reads a colour's meaning."""

import statistics
from dataclasses import dataclass, field

from core.chunking import headers as hd
from core.chunking import rows as rw
from core.chunking.legend import GLYPHS
from core.chunking.marks import cluster_1d
from core.models.blocks import BBox, Page, Word
from core.models.tables import Cell, Legend, Mark, Matrix, Row


@dataclass
class Grid:
    cols: list[float]  # column centres, left to right
    rows: list[float]  # row centres, top to bottom
    cells: dict[tuple[int, int], list[Mark]]
    stray: list[Mark] = field(default_factory=list)


def build_grid(marks: list[Mark]) -> Grid | None:
    if len(marks) < 4:
        return None
    mw = statistics.median(m.box.w for m in marks)
    mh = statistics.median(m.box.h for m in marks)
    col_groups = cluster_1d([m.box.cx for m in marks], 0.5 * mw)
    core = [g for g in col_groups if len(g) >= 2]
    if len(core) < 2:
        return None
    cx = [statistics.mean(marks[i].box.cx for i in g) for g in core]
    spacing = statistics.median(b - a for a, b in zip(cx, cx[1:], strict=False))
    keep = [
        g
        for g in col_groups
        if len(g) >= 2
        or min(abs(statistics.mean(marks[i].box.cx for i in g) - c) for c in cx) <= 1.6 * spacing
    ]
    col_centres = [statistics.mean(marks[i].box.cx for i in g) for g in keep]
    order = sorted(range(len(keep)), key=lambda k: col_centres[k])
    centres = [col_centres[k] for k in order]
    in_grid = {i: c for c, k in enumerate(order) for i in keep[k]}
    stray = [m for i, m in enumerate(marks) if i not in in_grid]
    gm = [(i, marks[i]) for i in in_grid]
    row_groups = cluster_1d([m.box.cy for _, m in gm], 0.5 * mh)
    row_cy = [statistics.mean(gm[i][1].box.cy for i in g) for g in row_groups]
    cells: dict[tuple[int, int], list[Mark]] = {}
    for r, g in enumerate(row_groups):
        for j in g:
            idx, m = gm[j]
            cells.setdefault((r, in_grid[idx]), []).append(m)
    return Grid(centres, row_cy, cells, stray)


def _modifiers(
    page: Page, grid: Grid, legend: Legend | None
) -> tuple[dict[tuple[int, int], tuple[str, ...]], list[Word]]:
    """Glyphs ('+') sitting on a mark add a meaning the legend gives them."""
    names = dict(legend.glyphs) if legend else {}
    out: dict[tuple[int, int], list[str]] = {}
    used: list[Word] = []
    for w in page.words:
        g = w.text.strip()
        if g not in GLYPHS:
            continue
        for key, ms in grid.cells.items():
            if any(w.box.overlaps(m.box, pad=3.0) for m in ms):
                out.setdefault(key, []).append(names.get(g, f"unexplained glyph {g!r}"))
                used.append(w)
    return {k: tuple(v) for k, v in out.items()}, used


def _caption(page: Page, top: float, x_lo: float, x_hi: float) -> tuple[str, list[Word]]:
    """The tallest text line above the table that overlaps its width. The whole line is taken
    (a title can start left of the table), stopping at a wide gap so 'Print this section' is not
    glued on."""
    above = [
        w for w in page.words if w.rotation == 0.0 and w.box.y1 <= top and w.box.y0 >= top - 260.0
    ]
    cands = [w for w in above if w.box.x1 >= x_lo and w.box.x0 <= x_hi]
    if not cands:
        return "", []
    tallest = max(cands, key=lambda w: w.box.h)
    line = sorted(
        (w for w in above if abs(w.box.cy - tallest.box.cy) <= 4.0), key=lambda w: w.box.x0
    )
    start = next(i for i, w in enumerate(line) if w is tallest)
    lo = start
    while lo > 0 and line[lo].box.x0 - line[lo - 1].box.x1 <= 30.0:
        lo -= 1
    hi = start
    while hi + 1 < len(line) and line[hi + 1].box.x0 - line[hi].box.x1 <= 30.0:
        hi += 1
    chosen = line[lo : hi + 1]
    return " ".join(w.text for w in chosen), chosen


def _header_notes(page: Page, top: float, x_lo: float, x_hi: float) -> tuple[list[str], list[Word]]:
    """Text in the header band to the right of the marks (beside a NOTES title): a caveat that applies
    to the whole table. The title itself is accounted for but is not a caveat."""
    ws = [
        w
        for w in page.words
        if w.rotation == 0.0
        and top - 70.0 <= w.box.y0
        and w.box.y1 <= top + 2.0
        and w.box.x0 >= x_lo
        and w.box.x1 <= x_hi + 2.0
    ]
    ws.sort(key=lambda w: (round(w.box.y0 / 3), w.box.x0))
    text = " ".join(w.text for w in ws if w.text.strip().upper() != "NOTES")
    return ([text] if text else []), ws


def _footnotes(
    page: Page, bottom: float, x_lo: float, x_hi: float, skip: tuple[BBox, ...]
) -> tuple[list[str], list[Word]]:
    out = [
        w
        for w in page.words
        if w.rotation == 0.0
        and w.box.w >= 150.0
        and bottom <= w.box.y0 <= bottom + 60.0
        and w.box.x1 >= x_lo
        and w.box.x0 <= x_hi
        and not any(w.box.overlaps(b) for b in skip)
    ]
    out.sort(key=lambda w: (w.box.y0, w.box.x0))
    return [w.text for w in out], out


def build_matrix(
    page: Page, marks: list[Mark], legend: Legend | None, legend_page: int | None
) -> Matrix | None:
    grid = build_grid(marks)
    if grid is None:
        return None
    spacing = statistics.median(b - a for a, b in zip(grid.cols, grid.cols[1:], strict=False))
    mw = [m for ms in grid.cells.values() for m in ms]
    top, bottom = min(m.box.y0 for m in mw), max(m.box.y1 for m in mw)
    used: list[Word] = []
    heads = _column_headers(page, grid, top, spacing, used)
    seps, sep_x = rw.separators(
        page.lines, top - 40.0, bottom + 40.0, grid.cols[0] - 40.0, grid.cols[-1]
    )
    bounds = rw.bands(grid.rows, seps)
    first_x0 = min(m.box.x0 for m in mw)
    lx0 = rw.label_x0(list(page.words), bounds, first_x0) or first_x0 - 100.0
    rows = _rows(page, grid, bounds, (lx0, first_x0, grid.cols[-1] + spacing / 2, sep_x), used)
    mods, glyph_words = _modifiers(page, grid, legend)
    used += glyph_words
    x_hi = sep_x if sep_x else grid.cols[-1] + spacing / 2
    caption, cap_words = _caption(page, top - 1.0, lx0, x_hi)
    foot, foot_words = _footnotes(page, bottom, lx0, x_hi, legend.text_boxes if legend else ())
    hnotes, hwords = (
        _header_notes(page, top, grid.cols[-1] + spacing / 2 + 2.0, sep_x) if sep_x else ([], [])
    )
    foot = hnotes + foot
    used += cap_words + foot_words + hwords
    cells = tuple(
        Cell(r, c, ms[0], mods.get((r, c), ())) for (r, c), ms in sorted(grid.cells.items())
    )
    box = BBox(lx0 - 3.0, top - 20.0, x_hi, bounds[-1][1])
    stray = tuple(grid.stray) + tuple(m for ms in grid.cells.values() for m in ms[1:])
    return Matrix(
        page.number,
        caption,
        tuple(heads),
        tuple(rows),
        cells,
        legend,
        legend_page,
        tuple(foot),
        box,
        tuple(used),
        tuple(stray),
        tuple(grid.cols),
    )


def _column_headers(
    page: Page, grid: Grid, top: float, spacing: float, used: list[Word]
) -> list[str]:
    runs = hd.rotated_runs(list(page.words))
    got, left = hd.match_rotated(runs, grid.cols, top, spacing)
    horiz = hd.horizontal_headers(list(page.words), grid.cols, top, spacing)
    out = []
    for i in range(len(grid.cols)):
        if i in got:
            out.append(got[i].text)
            used.extend(got[i].words)
        elif i in horiz:
            out.append(hd.join_words(horiz[i]))
            used.extend(horiz[i])
        else:
            out.append("")
    for run in left:  # row-axis titles such as "Segment": accounted for, not column headers
        used.extend(run.words)
    return out


def _rows(
    page: Page,
    grid: Grid,
    bounds: list[tuple[float, float]],
    extent: tuple[float, float, float, float],
    used: list[Word],
) -> list[Row]:
    lx0, first_x0, notes_lo, sep_x = extent
    out = []
    for r, band in enumerate(bounds):
        label, detail, words = rw.row_text(list(page.words), band, lx0, first_x0)
        note: str = ""
        nwords: list[Word] = []
        if sep_x:
            note, nwords = rw.notes_text(list(page.words), band, notes_lo + 4.0, sep_x)
        used.extend(words + nwords)
        out.append(Row(r, label, detail, note, grid.rows[r]))
    return out
