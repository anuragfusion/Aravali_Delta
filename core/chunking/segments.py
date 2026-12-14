"""A second row-axis column: segment names left of the row labels.

Two layouts are read. RULED (Chubb's "Segment | Business Type", ADR 0036): names bold and centred on their
group, a short rule between groups that stops before the row labels; the rules are the boundary, never the
midpoint between two names (groups of different sizes put a midpoint on a row). HEADED (AmTrust's
"Segment | Class Type", ADR 0059): the column has its own header cell on the column headers' line; each
name is printed once at the TOP of its group and covers the rows down to the next name; no rules, names
not necessarily bold, and one name may cover a whole page (the header says the column is there).
A table that already has group headings in its label column is left alone; the ruled layout is tried first.
"""

from dataclasses import replace

from core.chunking.marks import cluster_1d
from core.models.blocks import Page, Word
from core.models.tables import Row
from core.parsing.params import PARAMS

Band = tuple[float, float, str]  # (top, bottom, segment name)

MIN_RULE = 10.0  # shorter strokes are marks on the page, not a boundary
MIN_BANDS = 2  # one band is a column with a single name, not a grouping (ruled layout only)


def _boundaries(page: Page, label_x0: float, rows: list[Row]) -> list[float]:
    """y of every horizontal rule that ends left of the labels, within the rows' own extent."""
    pitch = (rows[-1].cy - rows[0].cy) / max(1, len(rows) - 1)
    lo, hi = rows[0].cy - pitch, rows[-1].cy + pitch
    ys = sorted(
        (ln.y0 + ln.y1) / 2
        for ln in page.lines
        if abs(ln.y1 - ln.y0) < 2.0 and ln.x1 - ln.x0 >= MIN_RULE and ln.x1 <= label_x0
    )
    inside = [y for y in ys if lo <= y <= hi]
    return [min(g) for g in _groups(inside)]


def _groups(ys: list[float]) -> list[list[float]]:
    return [[ys[i] for i in g] for g in cluster_1d(ys, 2.0)] if ys else []


def _name(words: list[Word]) -> str:
    lines = sorted(
        (
            sorted((words[i] for i in g), key=lambda w: w.box.x0)
            for g in cluster_1d(_cys(words), 3.0)
        ),
        key=lambda ln: sum(w.box.cy for w in ln) / len(ln),
    )
    return " ".join(w.text for ln in lines for w in ln)


def _cys(words: list[Word]) -> list[float]:
    return [w.box.cy for w in words]


def segment_bands(page: Page, label_x0: float, rows: list[Row], used: list[Word]) -> list[Band]:
    """The bands between consecutive boundary rules that hold a bold name left of the labels. Words
    taken are added to `used`. Fewer than MIN_BANDS named bands is not a grouping: none are returned."""
    if len(rows) < MIN_BANDS:
        return []
    claimed = set(used)
    ys = _boundaries(page, label_x0, rows)
    bold = [
        w
        for w in page.words
        if w.bold and w.rotation == 0.0 and w.box.x1 <= label_x0 and w not in claimed
    ]
    bands: list[Band] = []
    taken: list[Word] = []
    for top, bottom in zip(ys, ys[1:], strict=False):
        mine = [w for w in bold if top <= w.box.cy < bottom]
        if mine:
            bands.append((top, bottom, _name(mine)))
            taken += mine
    if len(bands) < MIN_BANDS:
        return []
    used.extend(taken)
    return bands


def apply_segments(rows: list[Row], bands: list[Band]) -> list[Row]:
    """Each row without a section takes the band that encloses it."""
    out = []
    for row in rows:
        name = next((t for top, bottom, t in bands if top <= row.cy < bottom), "")
        out.append(replace(row, section=row.section or name))
    return out


def _title(page: Page, label_x0: float, header: list[Word], claimed: set[Word]) -> list[Word]:
    """The header cell of a column left of the labels, on the column headers' own line."""
    if not header:
        return []
    hy = sorted(w.box.cy for w in header)[len(header) // 2]
    tol = max(w.box.y1 - w.box.y0 for w in header) / 2
    return [
        w for w in page.words
        if w.rotation == 0.0 and w.box.x1 <= label_x0 and abs(w.box.cy - hy) <= tol and w not in claimed
    ]  # fmt: skip


def _names(words: list[Word]) -> list[tuple[float, str, list[Word]]]:
    """(cy of the first line, name, words): lines closer than `segment_wrap_heights` word heights are
    one wrapped name."""
    lines = sorted(
        (
            sorted((words[i] for i in g), key=lambda w: w.box.x0)
            for g in cluster_1d(_cys(words), 3.0)
        ),
        key=lambda ln: sum(w.box.cy for w in ln) / len(ln),
    )
    out: list[tuple[float, str, list[Word]]] = []
    prev = None
    for ln in lines:
        cy, h = sum(w.box.cy for w in ln) / len(ln), max(w.box.y1 - w.box.y0 for w in ln)
        text = " ".join(w.text for w in ln)
        if out and prev is not None and cy - prev < PARAMS.segment_wrap_heights * h:
            top, name, ws = out[-1]
            out[-1] = (top, f"{name} {text}", ws + ln)
        else:
            out.append((cy, text, list(ln)))
        prev = cy
    return out


Headed = tuple[list[Band], bool]  # (bands, continues: the column is there with no name in it)


def _column_words(
    page: Page, label_x0: float, rows: list[Row], title: list[Word], claimed: set[Word]
) -> list[Word]:
    """The unclaimed words under the header cell, left of the labels, within the rows' extent."""
    pitch = (rows[-1].cy - rows[0].cy) / max(1, len(rows) - 1) or (rows[0].cy - title[0].box.cy)
    lo = max(w.box.y1 for w in title)
    x0 = min(w.box.x0 for w in title)
    left = x0 - (label_x0 - x0) / 2
    return [
        w for w in page.words
        if w.rotation == 0.0 and w not in claimed and w not in title and left <= w.box.x0
        and w.box.x1 <= label_x0 and lo < w.box.cy < rows[-1].cy + pitch / 2
    ]  # fmt: skip


def _starts(rows: list[Row], words: list[Word]) -> list[tuple[int, str, list[Word]]]:
    """(first row, name, words) for each name beside a row, in row order. A name printed again on the
    following rows (a guide that repeats the group on every row, ADR 0061) is the same group."""
    pitch = (rows[-1].cy - rows[0].cy) / max(1, len(rows) - 1) or float("inf")
    starts: list[tuple[int, str, list[Word]]] = []
    for top, name, ws in _names(words):
        r = min(range(len(rows)), key=lambda i: abs(rows[i].cy - top))
        if abs(rows[r].cy - top) > pitch / 2 or (starts and r <= starts[-1][0]):
            continue
        if starts and starts[-1][1] == name:
            starts[-1] = (starts[-1][0], name, starts[-1][2] + ws)
        else:
            starts.append((r, name, ws))
    return starts


def headed_column(
    page: Page, label_x0: float, rows: list[Row], used: list[Word], header: list[Word]
) -> Headed:
    """A HEADED segment column (see the module note): its bands, and whether the column is there but
    empty (its group runs on from the previous page). Fail-safe, nothing read, unless the column has a
    header cell, its first name starts at the table's first row, and it GROUPS rows: each name covers two
    rows on average, at least (names on most rows are a second label column, such as a description
    beside a code)."""
    claimed = set(used)
    title = _title(page, label_x0, header, claimed)
    if not rows or not title:
        return [], False
    words = _column_words(page, label_x0, rows, title, claimed)
    if not words:
        return [], True
    starts = _starts(rows, words)
    if not starts or starts[0][0] != 0 or len(starts) * PARAMS.segment_rows_per_name > len(rows):
        return [], False
    used.extend(title + [w for _, _, ws in starts for w in ws])
    ys = [rows[r].cy - 0.01 for r, _, _ in starts] + [float("inf")]
    return [(ys[i], ys[i + 1], name) for i, (_, name, _) in enumerate(starts)], False
