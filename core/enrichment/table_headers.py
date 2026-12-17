"""Where a table's column headers are printed (ADR 0058, T2), moved out of table_cells.py unchanged.

A header is found as whole runs, consecutive on a line (a gap of at most a word's height), or over two
stacked lines, or as a rotated run, above the table's first placed row, exactly once.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from core.chunking.headers import box_of, rotated_runs
from core.chunking.label_beside import plain_words
from core.chunking.vision import norm
from core.models.blocks import BBox, Page, Word

HEADER_NOT_FOUND = "header_not_found"
HEADER_FOUND_TWICE = "header_found_twice"


@dataclass(frozen=True)
class _Head:
    text: str  # as printed
    box: BBox
    cx: float  # the column's centre (a rotated header: where it starts)


def _next_right(words: list[Word], w: Word) -> Word | None:
    """The nearest run right of `w` on its line, at most a word's height away."""
    right = [
        v
        for v in words
        if v.box.cx > w.box.x1
        and v.box.y0 <= w.box.cy <= v.box.y1
        and v.box.x0 - w.box.x1 <= w.box.h
    ]
    return min(right, key=lambda v: v.box.x0, default=None)


def _starts_line(words: list[Word], w: Word) -> bool:
    """No run ends within a word's height left of `w` on its line."""
    return not any(
        v.box.cx < w.box.x0 and v.box.y0 <= w.box.cy <= v.box.y1 and w.box.x0 - v.box.x1 <= w.box.h
        for v in words
    )


def _runs(words: list[Word], start: Word, target: str) -> list[tuple[list[Word], str]]:
    """Runs from `start` rightward whose joined text is `target` or a whole-word prefix of it."""
    out: list[tuple[list[Word], str]] = []
    seq: list[Word] = []
    cur: Word | None = start
    while cur is not None:
        seq = [*seq, cur]
        acc = norm(" ".join(w.text for w in seq))
        if acc != target and not target.startswith(acc + " "):
            break
        out.append((seq, acc))
        cur = None if acc == target else _next_right(words, cur)
    return out


def _below(words: list[Word], seq: list[Word], rest: str) -> list[list[Word]]:
    """The rest of a header on the next line down, under the first line's words."""
    b = box_of(seq)
    starts = [
        w
        for w in words
        if b.y1 <= w.box.cy and w.box.y0 - b.y1 <= b.h and w.box.x0 < b.x1 and b.x0 < w.box.x1
    ]
    return [s for w in starts for s, acc in _runs(words, w, rest) if acc == rest]


def _header(page: Page, column: str, top: float) -> list[_Head]:
    target = norm(column)
    words = [w for w in plain_words(page) if w.box.y1 <= top]
    seqs: dict[tuple[BBox, ...], list[Word]] = {}
    for w in words if target else ():
        for seq, acc in _runs(words, w, target):
            more: list[list[Word]] = (
                [[]] if acc == target else _below(words, seq, target[len(acc) + 1 :])
            )
            seqs |= {tuple(x.box for x in seq + m): seq + m for m in more}
    hits = [_Head(" ".join(w.text for w in s), box_of(s), box_of(s).cx) for s in seqs.values()]
    hits += [
        _Head(r.text, box_of(list(r.words)), r.start_x)
        for r in rotated_runs(list(page.words))
        if target and norm(r.text) == target and r.start_y <= top
    ]
    return hits


@dataclass(frozen=True)
class Fence:
    """A table's own region where the page prints other verified tables (default: the whole page)."""

    left: float = -math.inf
    right: float = math.inf
    top: float = -math.inf

    def holds(self, h: _Head) -> bool:
        return self.left <= h.cx < self.right and h.box.y0 >= self.top


def fence(own: BBox | None, others: Sequence[BBox]) -> Fence:
    """`own`, `others`: the placed rows of this table and of the page's other tables. A table beside
    this one (rows on the same lines) ends the region at its class-name column, and one left of it
    starts the region at this table's own; a table above (overlapping columns) starts it below that
    table's last row. Every edge is a measured row box: a table with no placed row fences nothing."""
    if own is None:
        return Fence()
    left, right, top = -math.inf, math.inf, -math.inf
    for o in others:
        if o.y0 < own.y1 and own.y0 < o.y1:
            right = min(right, o.x0) if o.x0 > own.x0 else right
            left = max(left, own.x0) if o.x0 < own.x0 else left
        elif o.x0 < own.x1 and own.x0 < o.x1 and o.y1 <= own.y0:
            top = max(top, o.y1)
    return Fence(left, right, top)


def _heads(
    page: Page, columns: Sequence[str], top: float, region: Fence = Fence()
) -> dict[str, _Head | str]:
    """Each column's header, among the copies in this table's region. One found twice (a title naming
    it) is the copy on the line of the headers found once; with none to settle it, or two on that
    line, it is refused."""
    hits = {c.strip(): [h for h in _header(page, c, top) if region.holds(h)] for c in columns}
    once = [h[0].box for h in hits.values() if len(h) == 1]
    lo, hi = min((b.y0 for b in once), default=0.0), max((b.y1 for b in once), default=0.0)
    out: dict[str, _Head | str] = {}
    for col, h in hits.items():
        on = [x for x in h if x.box.y0 < hi and lo < x.box.y1] if len(h) > 1 else h
        out[col] = on[0] if len(on) == 1 else HEADER_FOUND_TWICE if h else HEADER_NOT_FOUND
    return out
