"""Rows of a symbol matrix: which text belongs to which row, from separators when the document
draws them and from midpoints when it does not."""

import re
import statistics
from dataclasses import dataclass, replace

from core.chunking.marks import cluster_1d
from core.models.blocks import Line, Word
from core.models.tables import Mark, Row

# VERIFY: that a column whose every cell is a number ("3721"), a number with a suffix ("8810-01") or
# numbers in brackets ("(5075; 1711)") is an industry code BESIDE the class, not the class. Seen on one
# guide (Chubb Small Business Appetite Guide, Dec 2023, "SIC Code"); docs/verify.md, ADR 0061.
_CODE = re.compile(r"\(?\d{2,6}(?:[.-]\d{1,4})?(?:\s*[;,/]\s*\d{2,6}(?:[.-]\d{1,4})?)*\)?")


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


def merge_ruled(
    row_cy: list[float], cells: dict[tuple[int, int], list[Mark]], seps: list[float]
) -> tuple[list[float], dict[tuple[int, int], list[Mark]]]:
    """Rows that share one ruled band and no column are one row (ADR 0065). A cell printing two lines
    ("NA" over "BOP") puts its mark off the row's centre, where it clusters as a row of its own and the
    rules are then not used at all. The merged row keeps the fuller row's centre. An unruled table, and
    rows whose columns overlap, are left as they are; so are rows above the first rule or below the last,
    where a band has no edge (a caption or a footer would join the table)."""
    if not seps or len(row_cy) < 2:
        return row_cy, cells
    edges = [-1e9, *seps, 1e9]
    band = [
        next(k for k in range(len(edges) - 1) if edges[k] <= cy < edges[k + 1]) for cy in row_cy
    ]
    cols = [{c for (r, c) in cells if r == i} for i in range(len(row_cy))]
    groups: list[list[int]] = []
    for i in range(len(row_cy)):  # top to bottom
        taken = set().union(*(cols[j] for j in groups[-1])) if groups else set()
        bounded = (
            0 < band[i] < len(edges) - 2
        )  # between two rules, never above the first or below the last
        if groups and bounded and band[groups[-1][0]] == band[i] and not taken & cols[i]:
            groups[-1].append(i)
        else:
            groups.append([i])
    if all(len(g) == 1 for g in groups):
        return row_cy, cells
    remap = {i: n for n, g in enumerate(groups) for i in g}
    centres = [row_cy[max(g, key=lambda i: len(cols[i]))] for g in groups]
    merged: dict[tuple[int, int], list[Mark]] = {}
    for (r, c), ms in cells.items():
        merged.setdefault((remap[r], c), []).extend(ms)
    return centres, merged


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


def _columns(words: list[Word], bounds: list[tuple[float, float]], left_of: float) -> list[float]:
    """Left edges of the text columns left of the grid present in at least 40% of the rows, in order."""
    cands: dict[int, set[int]] = {}
    for w in words:
        if w.rotation != 0.0 or w.box.x1 > left_of - 2.0:
            continue
        for r, (top, bot) in enumerate(bounds):
            if top <= w.box.cy < bot:
                cands.setdefault(round(w.box.x0 / 3), set()).add(r)
    return sorted(b * 3.0 for b, rows in cands.items() if len(rows) >= max(2, 0.4 * len(bounds)))


def label_x0(words: list[Word], bounds: list[tuple[float, float]], left_of: float) -> float | None:
    """The left edge of the column of row labels: the nearest-to-grid text column present in at
    least 40% of the rows. Sidebars and segment titles fall outside it."""
    ok = _columns(words, bounds, left_of)
    return ok[-1] if ok else None


@dataclass(frozen=True)
class CodeColumn:
    """A row-label column of codes beside a headed column of names (ADR 0061)."""

    name_x0: float  # where the names start: the class, now the label column
    code_x0: float  # where the codes start: the names end before it
    codes: tuple[str, ...]  # per row, "<the code column's header> <code>"; "" for a row without one
    words: tuple[Word, ...]  # the code cells and the two header cells, accounted for


def _header_line(words: list[Word], header: list[Word]) -> list[Word]:
    """The other words on the column headers' own line (`header` holds the marks' header cells)."""
    if not header:
        return []
    hy = sorted(w.box.cy for w in header)[len(header) // 2]
    tol = max(w.box.h for w in header) / 2
    own = set(header)
    return [w for w in words if w.rotation == 0.0 and abs(w.box.cy - hy) <= tol and w not in own]


def _row_codes(
    words: list[Word],
    bounds: list[tuple[float, float]],
    name_x0: float,
    code_col: float,
    left_of: float,
) -> list[Word | None] | None:
    """Per row, the right-most word before the marks when it reaches into the code column and is a code.
    None for the whole table as soon as one such word is not a code: then it is no code column."""
    out: list[Word | None] = []
    for top, bot in bounds:
        ws = [
            w for w in words
            if w.rotation == 0.0 and top <= w.box.cy < bot and w.box.x0 >= name_x0 - 3.0 and w.box.x1 <= left_of
        ]  # fmt: skip
        last = max(ws, key=lambda w: w.box.x1, default=None)
        if last is None or last.box.x1 <= code_col:
            out.append(None)  # nothing in this row's code cell
        elif _CODE.fullmatch(last.text.strip()):
            out.append(last)
        else:
            return None
    return out


def code_column(
    words: list[Word],
    bounds: list[tuple[float, float]],
    label_x0: float,
    left_of: float,
    header: list[Word],
) -> CodeColumn | None:
    """The label column holds only codes and a column of names, under its own header cell, sits left of
    it: the names are the class and the codes are kept apart (ADR 0061). None, and the table is read as
    before, unless both hold."""
    cols = [x for x in _columns(words, bounds, left_of) if x < label_x0 - 3.0]
    per_row = _row_codes(words, bounds, cols[-1], label_x0, left_of) if cols else None
    found = [w for w in per_row or [] if w is not None]
    if per_row is None or len(found) < max(2, 0.4 * len(bounds)):
        return None
    code_x0 = min(w.box.x0 for w in found)
    line = _header_line(words, header)
    titles = [w for w in line if w.box.x0 >= cols[-1] - 3.0 and w.box.x1 <= code_x0]
    if not titles:
        return None
    heads = sorted((w for w in line if code_x0 < w.box.x1 <= left_of), key=lambda w: w.box.x0)
    name = " ".join(w.text for w in heads)
    codes = tuple(f"{name} {w.text.strip()}".strip() if w else "" for w in per_row)
    return CodeColumn(cols[-1], code_x0, codes, tuple(found + heads + titles))


def label_column(
    words: list[Word],
    bounds: list[tuple[float, float]],
    first_x0: float,
    head_words: list[Word],
    used: list[Word],
) -> tuple[float, float, CodeColumn | None]:
    """(left edge, right edge, codes) of the row labels: the nearest-to-grid text column, unless it holds
    only codes beside a headed column of names, which are then the labels (ADR 0061)."""
    lx0 = label_x0(words, bounds, first_x0) or first_x0 - 100.0
    coded = code_column(words, bounds, lx0, first_x0, head_words)
    if coded is None:
        return lx0, first_x0, None
    used.extend(coded.words)
    return coded.name_x0, coded.code_x0 - 0.5, coded


def with_codes(rows: list[Row], coded: CodeColumn | None) -> list[Row]:
    """Each row's code. The name cell under its own header holds only the name, so a name wrapped onto
    a second line is one name, not a name and a note."""
    if coded is None:
        return rows
    return [
        replace(
            r,
            code=coded.codes[r.index],
            label=" ".join(x for x in (r.label, r.detail) if x),
            detail="",
        )
        for r in rows
    ]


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
