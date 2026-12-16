"""Rebuild a symbol-coded matrix from geometry: rows and columns come from where the marks sit,
labels from the text beside and above them. Nothing here reads a colour's meaning."""

import math
import statistics
from dataclasses import dataclass, field, replace

from core.chunking import headers as hd
from core.chunking import rows as rw
from core.chunking import segments as seg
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
    col_groups = cluster_1d([m.box.cx for m in marks], max(0.5 * mw, 4.0))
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
    own = {(m.box, m.symbol) for ms in grid.cells.values() for m in ms if m.symbol}
    for w in page.words:
        g = w.text.strip()
        if g not in GLYPHS or (w.box, g) in own:  # a symbol that IS the mark is not an overlay
            continue
        for key, ms in grid.cells.items():
            if any(w.box.overlaps(m.box, pad=3.0) for m in ms):
                out.setdefault(key, []).append(names.get(g, f"unexplained glyph {g!r}"))
                used.append(w)
    return {k: tuple(v) for k, v in out.items()}, used


def _caption(
    page: Page, top: float, x_lo: float, x_hi: float, claimed: frozenset[Word]
) -> tuple[str, list[Word]]:
    """The tallest text line above the table that overlaps its width. The whole line is taken
    (a title can start left of the table), stopping at a wide gap so 'Print this section' is not
    glued on. A word that already has a role (a column's header cell) is never the caption (ADR 0061)."""
    above = [
        w
        for w in page.words
        if w.rotation == 0.0 and w.box.y1 <= top and w.box.y0 >= top - 260.0 and w not in claimed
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


def _header_notes(
    page: Page, top: float, x_lo: float, x_hi: float, header_bottom: float
) -> tuple[list[str], list[Word]]:
    """Text in the header band to the right of the marks (beside a NOTES title): a caveat that applies
    to the whole table. It must START inside the header block: a note that begins below the header
    belongs to the first row, and applying it to every row would be a silent error."""
    ws = [
        w
        for w in page.words
        if w.rotation == 0.0
        and top - 70.0 <= w.box.y0 < header_bottom
        and w.box.y1 <= top + 2.0
        and w.box.x0 >= x_lo
        and w.box.x1 <= x_hi + 2.0
    ]
    ws.sort(key=lambda w: (round(w.box.y0 / 3), w.box.x0))
    lines = len({round(w.box.y0 / 3) for w in ws})
    # a single line is the column's TITLE ("NOTES", "Additional UW Guidelines"), not a caveat; caveats
    # are the further lines beside it (Travelers). The words are accounted for either way.
    text = " ".join(w.text for w in ws if w.text.strip().upper() != "NOTES") if lines > 1 else ""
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
    header_bottom = max(
        (w.box.y1 for w in used), default=top
    )  # only the column headers are in `used` yet
    head_words = list(used)
    seps, sep_x = _ruled(page, grid, top, bottom)
    bounds, ruled = rw.bands(grid.rows, seps)
    first_x0 = min(m.box.x0 for m in mw)
    lx0, label_hi, coded = rw.label_column(list(page.words), bounds, first_x0, head_words, used)
    n_lo, n_hi, n_title = _notes_zone(page, grid, top, spacing, sep_x)
    used += n_title
    ext = (lx0, label_hi, n_lo, n_hi, ruled, header_bottom)
    rows = rw.with_codes(_rows(page, grid, bounds, ext, used), coded)
    below = header_bottom if head_words else -math.inf  # a title above the headers is not a group
    rows = _sections(page, rows, (lx0, first_x0), used, below)
    rows, headed = _segments(page, rows, lx0, used, head_words)
    mods, glyph_words = _modifiers(page, grid, legend)
    used += glyph_words
    mark_words = {(m.box, m.symbol) for ms in grid.cells.values() for m in ms if m.symbol}
    used += [
        w for w in page.words if (w.box, w.text.strip()) in mark_words
    ]  # the symbols ARE the marks
    x_hi = sep_x if sep_x else grid.cols[-1] + spacing / 2
    context = _context(
        page,
        (top, bottom, header_bottom),
        (lx0, x_hi, sep_x, grid.cols[-1] + spacing / 2),
        legend,
        frozenset(used),
    )
    used += context.words
    m = _finish(
        page,
        grid,
        (rows, heads, mods, used),
        (context, legend, legend_page),
        (lx0, x_hi, bounds[-1][1], top),
    )
    return replace(m, segment_header=headed) if m is not None and headed else m


def _ruled(page: Page, grid: Grid, top: float, bottom: float) -> tuple[list[float], float]:
    """The table's horizontal rules; rows that share a ruled band and no column become one (ADR 0065)."""
    seps, sep_x = rw.separators(
        page.lines, top - 40.0, bottom + 40.0, grid.cols[0] - 40.0, grid.cols[-1]
    )
    grid.rows, grid.cells = rw.merge_ruled(grid.rows, grid.cells, seps)
    return seps, sep_x


def _segments(
    page: Page, rows: list[Row], lx0: float, used: list[Word], head_words: list[Word]
) -> tuple[list[Row], bool]:
    """A second row-axis column (segments.py): the ruled layout first (ADR 0036), then a headed column
    (ADR 0059). The flag says a headed column is there: its last group may run onto the next page."""
    if any(r.section for r in rows):  # a table with headings of its own is left alone
        return rows, False
    bands = seg.segment_bands(page, lx0, rows, used)
    if bands:
        return seg.apply_segments(rows, bands), False
    bands, continues = seg.headed_column(page, lx0, rows, used, head_words)
    return seg.apply_segments(rows, bands), bool(bands) or continues


def _finish(
    page: Page,
    grid: Grid,
    parts: tuple[list[Row], list[str], dict[tuple[int, int], tuple[str, ...]], list[Word]],
    framing: tuple["_Context", Legend | None, int | None],
    extent: tuple[float, float, float, float],
) -> Matrix:
    rows, heads, mods, used = parts
    context, legend, legend_page = framing
    lx0, x_hi, bottom, top = extent
    cells = tuple(
        Cell(r, c, ms[0], mods.get((r, c), ())) for (r, c), ms in sorted(grid.cells.items())
    )
    stray = tuple(grid.stray) + tuple(m for ms in grid.cells.values() for m in ms[1:])
    return Matrix(
        page.number,
        context.caption,
        tuple(heads),
        tuple(rows),
        cells,
        legend,
        legend_page,
        tuple(context.footnotes),
        BBox(lx0 - 3.0, top - 20.0, x_hi, bottom),
        tuple(used),
        stray,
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


@dataclass
class _Context:
    caption: str
    footnotes: list[str]
    words: list[Word]


def _context(
    page: Page,
    vertical: tuple[float, float, float],
    horizontal: tuple[float, float, float, float],
    legend: Legend | None,
    claimed: frozenset[Word],
) -> _Context:
    """The text that frames a table: its caption above, the caveats beside the notes header and
    the footnotes below."""
    top, bottom, header_bottom = vertical
    lx0, x_hi, sep_x, grid_right = horizontal
    caption, cap_words = _caption(page, top - 1.0, lx0, x_hi, claimed)
    foot, foot_words = _footnotes(page, bottom, lx0, x_hi, legend.text_boxes if legend else ())
    hnotes, hwords = (
        _header_notes(page, top, grid_right + 2.0, sep_x, header_bottom) if sep_x else ([], [])
    )
    return _Context(caption, hnotes + foot, cap_words + foot_words + hwords)


# VERIFY: rules that stop within 40pt of the last mark column mean there is no notes column (docs/verify.md)
MIN_NOTES_ROOM = 40.0


def _notes_zone(
    page: Page, grid: Grid, top: float, spacing: float, sep_x: float
) -> tuple[float, float, list[Word]]:
    """Where a notes column lives: right of the marks. A header right of the last column means the
    column exists and runs to the page edge (the rules often stop short of it). Without such a header
    it ends at the ruled edge, if any. Returns (left, right, header words); (0, 0, []) is none."""
    lo = grid.cols[-1] + spacing / 2
    if sep_x and sep_x - lo < MIN_NOTES_ROOM:
        # The row rules stop at the marks. Text beyond them is a side panel (AmTrust's and Chubb's
        # marketing columns), not a notes column: a real notes column sits under the same rules
        # (biBERK 256pt, Travelers 304pt of them past the last mark).
        return 0.0, 0.0, []
    title = [
        w
        for w in page.words
        if w.rotation == 0.0 and top - 70.0 <= w.box.y0 and w.box.y1 <= top + 2.0 and w.box.x0 >= lo
    ]
    if title:
        return lo, max(sep_x, page.width - 5.0), ([] if sep_x else title)
    return (lo, sep_x, []) if sep_x else (0.0, 0.0, [])


def _rows(
    page: Page,
    grid: Grid,
    bounds: list[tuple[float, float]],
    extent: tuple[float, float, float, float, bool, float],
    used: list[Word],
) -> list[Row]:
    lx0, first_x0, notes_lo, notes_hi, ruled, header_bottom = extent
    out = []
    for r, band in enumerate(bounds):
        label, detail, words = rw.row_text(
            list(page.words), band, (lx0, first_x0), grid.rows[r], ruled
        )
        note: str = ""
        nwords: list[Word] = []
        if notes_hi:
            nband = (
                (min(band[0], header_bottom), band[1]) if r == 0 else band
            )  # a first note may start above its marks
            note, nwords = rw.notes_text(list(page.words), nband, notes_lo, notes_hi)
        used.extend(words + nwords)
        out.append(Row(r, label, detail, note, grid.rows[r]))
    return out


def _sections(
    page: Page, rows: list[Row], extent: tuple[float, float], used: list[Word], below: float
) -> list[Row]:
    """Group headings: bold lines in the label column, a little left of the labels, that no row took,
    below the column headers (`below`): a bold title above them can start where the labels start, and
    is the table's caption (ADR 0065 addendum). Each row gets the headings above it (an ALL-CAPS line
    starts a group, a later line is a sub-group). Without headings, rows are returned untouched."""
    lx0, first_x0 = extent
    claimed = set(used)
    bold = [
        w
        for w in page.words
        if w.bold
        and w.rotation == 0.0
        and w not in claimed
        and w.box.cy > below
        and lx0 - 12.0 <= w.box.x0 < lx0 + 1.0
        and w.box.x1 <= first_x0
    ]
    if not bold:
        return rows
    lines = [
        sorted((bold[i] for i in g), key=lambda w: w.box.x0)
        for g in cluster_1d([w.box.cy for w in bold], 3.0)
    ]
    heads = sorted(
        (sum(w.box.cy for w in ln) / len(ln), " ".join(w.text for w in ln)) for ln in lines
    )
    used.extend(w for ln in lines for w in ln)
    top = sub = ""
    out, i = [], 0
    for row in rows:
        while i < len(heads) and heads[i][0] < row.cy:
            text = heads[i][1]
            if text.upper() == text and len(text) > 3:
                top, sub = text, ""
            else:
                sub = text
            i += 1
        out.append(replace(row, section=" > ".join(x for x in (top, sub) if x)))
    return out
