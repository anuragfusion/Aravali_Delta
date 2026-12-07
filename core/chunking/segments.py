"""A second row-axis column: segment names, bold and centred on their group, with a short rule between
groups that stops before the row labels (Chubb's "Segment | Business Type", ADR 0036).

The rules are the boundary, never the midpoint between two names: groups of different sizes put a
midpoint on a row. A table that already has group headings in its label column is left alone, and so is
one whose rules run on into the labels: a rule must END left of them to count.
"""

from dataclasses import replace

from core.chunking.marks import cluster_1d
from core.models.blocks import Page, Word
from core.models.tables import Row

Band = tuple[float, float, str]  # (top, bottom, segment name)

MIN_RULE = 10.0  # shorter strokes are marks on the page, not a boundary
MIN_BANDS = 2  # one band is a column with a single name, not a grouping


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
