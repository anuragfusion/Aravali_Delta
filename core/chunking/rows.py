"""Rows of a symbol matrix: which text belongs to which row, from separators when the document
draws them and from midpoints when it does not."""

import statistics

from core.chunking.marks import cluster_1d
from core.models.blocks import Line, Word


def separators(
    lines: tuple[Line, ...], y_lo: float, y_hi: float, x_lo: float, x_hi: float
) -> tuple[list[float], float]:
    """y of horizontal rules that run across the table, and the right-most x any of them reaches.
    A rule drawn in pieces (label part and mark part) is merged."""
    hs = [ln for ln in lines if abs(ln.y0 - ln.y1) < 0.6 and y_lo <= ln.y0 <= y_hi]
    groups = cluster_1d([ln.y0 for ln in hs], 1.0)
    ys: list[float] = []
    xmax = 0.0
    for g in groups:
        span = [hs[i] for i in g]
        lo, hi = min(min(s.x0, s.x1) for s in span), max(max(s.x0, s.x1) for s in span)
        if lo <= x_lo + 6.0 and hi >= x_hi - 6.0:
            ys.append(sum(s.y0 for s in span) / len(span))
            xmax = max(xmax, hi)
    return sorted(ys), xmax


def bands(row_cy: list[float], seps: list[float]) -> tuple[list[tuple[float, float]], bool]:
    """((top, bottom) per row, whether rules were used). Separators are used only if they put every row
    in a band of its own.
    The first band never reaches further above its row, nor the last below, than one row pitch:
    otherwise a caption or a footnote is read as part of the first or last row."""
    pitch = (
        statistics.median(b - a for a, b in zip(row_cy, row_cy[1:], strict=False))
        if len(row_cy) > 1
        else 20.0
    )
    edges = [-1e9, *seps, 1e9]
    own = [
        next((k for k in range(len(edges) - 1) if edges[k] <= cy < edges[k + 1]), -1)
        for cy in row_cy
    ]
    if seps and len(set(own)) == len(row_cy):
        out = [(edges[k], edges[k + 1]) for k in own]
    else:
        mids = [(a + b) / 2 for a, b in zip(row_cy, row_cy[1:], strict=False)]
        lo = [row_cy[0] - pitch / 2, *mids]
        hi = [*mids, row_cy[-1] + pitch / 2]
        out = list(zip(lo, hi, strict=True))
    out[0] = (max(out[0][0], row_cy[0] - pitch), out[0][1])
    out[-1] = (out[-1][0], min(out[-1][1], row_cy[-1] + pitch))
    return out, bool(seps) and len(set(own)) == len(row_cy)


def label_x0(words: list[Word], bounds: list[tuple[float, float]], left_of: float) -> float | None:
    """The left edge of the column of row labels: the nearest-to-grid text column present in at
    least 40% of the rows. Sidebars and segment titles fall outside it."""
    cands: dict[int, set[int]] = {}
    for w in words:
        if w.rotation != 0.0 or w.box.x1 > left_of - 2.0:
            continue
        for r, (top, bot) in enumerate(bounds):
            if top <= w.box.cy < bot:
                cands.setdefault(round(w.box.x0 / 3), set()).add(r)
    ok = [b for b, rows in cands.items() if len(rows) >= max(2, 0.4 * len(bounds))]
    return max(ok) * 3.0 if ok else None


def row_text(
    words: list[Word],
    band: tuple[float, float],
    x_range: tuple[float, float],
    cy: float = 0.0,
    ruled: bool = True,
) -> tuple[str, str, list[Word]]:
    """(label, detail, words used). In a ruled table the label is the leading bold lines, else the
    first line. Without rules a band can also hold a group heading, so the label is the line
    nearest the row's marks, and bold lines are left for the heading pass."""
    x_lo, x_hi = x_range
    mine = [
        w
        for w in words
        if w.rotation == 0.0
        and band[0] <= w.box.cy < band[1]
        and w.box.x0 >= x_lo - 3.0
        and w.box.x1 <= x_hi
    ]
    if not mine:
        return "", "", []
    groups = cluster_1d([w.box.cy for w in mine], 3.0)
    lines = [sorted((mine[i] for i in g), key=lambda w: w.box.x0) for g in groups]
    text = [" ".join(w.text for w in ln) for ln in lines]
    if not ruled:
        centre = [sum(w.box.cy for w in ln) / len(ln) for ln in lines]
        near = min(range(len(lines)), key=lambda i: abs(centre[i] - cy))
        rest = [i for i in range(len(lines)) if i != near and not all(w.bold for w in lines[i])]
        used = [w for i in [near, *rest] for w in lines[i]]
        return text[near], " ".join(text[i] for i in rest), used
    lead = 0
    while lead < len(lines) and all(w.bold for w in lines[lead]):
        lead += 1
    lead = max(lead, 1)
    return " ".join(text[:lead]), " ".join(text[lead:]), mine


def notes_text(
    words: list[Word], band: tuple[float, float], x_lo: float, x_hi: float
) -> tuple[str, list[Word]]:
    mine = [
        w
        for w in words
        if w.rotation == 0.0
        and band[0] <= w.box.cy < band[1]
        and w.box.x0 >= x_lo
        and w.box.x1 <= x_hi + 2.0
    ]
    mine.sort(key=lambda w: (round(w.box.y0 / 3), w.box.x0))
    return " ".join(w.text for w in mine), mine
