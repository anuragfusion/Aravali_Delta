"""A class label that WRAPS over lines, proved printed in ONE column by geometry (rule B5). Pure, no IO.

Contiguous text misses a label whose lines the PDF text layer interleaves with other columns' words.
Here a label's words are walked over the page's printed runs (`Word`s, rotation 0):

- inside a run the next label word must be the very next token of that run;
- a run is left only from its LAST token, to the first token of another run, on the same line (just to
  the right) or on the next line at the first run's left edge. A next line wraps only if its run is not
  a new MARKED item, and either the label's first run is marked (a continuation of a marked item) or the
  next word would not have fit on the line (the column's right edge is the widest run at that edge).

A run is MARKED when its first piece is a symbol that another run of the column starts with too (a
repeated bullet), or a lone small glyph sits just left of it. Existence only: it says the label is
printed. The citation still comes from a chunk that holds its words in order (`wrapped_reason`).
"""

from collections.abc import Iterator
from dataclasses import dataclass

from core.chunking.vision import norm
from core.config.settings import WrapGeometry
from core.models.blocks import BBox, Page

NOT_IN_CHUNK = "not_in_chunk"
LABEL_SPLIT_ACROSS_CHUNKS = "label_split_across_chunks"


@dataclass(frozen=True)
class _Run:
    toks: tuple[str, ...]
    box: BBox
    n: int  # characters of the normalised text, for the width estimate
    first: str  # the first whitespace piece of the raw text
    lone: bool  # exactly one non-space character


class _Walker:
    def __init__(self, page: Page, rules: WrapGeometry) -> None:
        self.r = rules
        self.runs = [
            _Run(
                tuple(t.split()),
                w.box,
                len(t) or 1,
                (w.text.split() or [""])[0],
                len(w.text.strip()) == 1,
            )
            for w in page.words
            if w.rotation == 0.0
            for t in [norm(w.text)]
        ]
        self._marked: dict[int, bool] = {}

    def h(self, b: BBox) -> float:
        return max(b.y1 - b.y0, self.r.min_line_height)

    def in_column(self, b: BBox, c: BBox) -> bool:
        h = self.h(b)
        return (
            abs(c.x0 - b.x0) <= self.r.left_edge * h
            and abs(c.cy - b.cy) <= self.r.column_window * h
        )

    def col_right(self, b: BBox) -> float:
        return max((u.box.x1 for u in self.runs if self.in_column(b, u.box)), default=b.x1)

    def marked(self, i: int) -> bool:
        if i not in self._marked:
            self._marked[i] = self._repeats(i) or self._glyph_left(i)
        return self._marked[i]

    def _repeats(self, i: int) -> bool:
        run = self.runs[i]
        if not run.first or any(ch.isalnum() for ch in run.first):
            return False
        return any(
            j != i and u.first == run.first and self.in_column(run.box, u.box)
            for j, u in enumerate(self.runs)
        )

    def _glyph_left(self, i: int) -> bool:
        b, r = self.runs[i].box, self.r
        h = self.h(b)
        return any(
            u.lone
            and (u.box.x1 - u.box.x0) < r.marker_width * h
            and b.x0 - r.marker_reach * h <= u.box.x0 < b.x0
            and abs(u.box.cy - b.cy) <= r.marker_dy * h
            for j, u in enumerate(self.runs)
            if j != i
        )

    def can_leave(self, trail: tuple[int, ...], j: int) -> bool:
        p, c, first = self.runs[trail[-1]].box, self.runs[j], self.runs[trail[0]]
        h, r = self.h(p), self.r
        dy = c.box.cy - p.cy
        if abs(dy) <= r.same_line_dy * h:
            return p.x1 - 1 <= c.box.x0 <= p.x1 + r.same_line_gap * h
        if not (r.same_line_dy * h < dy <= r.next_line_dy * h):
            return False
        if abs(c.box.x0 - first.box.x0) > r.left_edge * h or self.marked(j):
            return False
        if self.marked(trail[0]):
            return True
        width = (c.box.x1 - c.box.x0) * (len(c.toks[0]) + 1) / c.n
        return p.x1 + width >= self.col_right(first.box) - r.fit_slack


def _steps(
    wk: _Walker, want: list[str], trail: tuple[int, ...], ti: int, k: int
) -> Iterator[tuple[int, ...]]:
    if k == len(want):
        yield trail
        return
    run = wk.runs[trail[-1]]
    if ti + 1 < len(run.toks):  # inside the run: the very next token
        if run.toks[ti + 1] == want[k]:
            yield from _steps(wk, want, trail, ti + 1, k + 1)
        return
    for j, c in enumerate(wk.runs):
        if c.toks and c.toks[0] == want[k] and wk.can_leave(trail, j):
            yield from _steps(wk, want, trail + (j,), 0, k + 1)


def wrapped_occurrences(page: Page, label: str, rules: WrapGeometry) -> list[tuple[BBox, ...]]:
    """Every place the label is printed over one column, as the boxes of the runs it used."""
    want = norm(label).split()
    if not want:
        return []
    wk = _Walker(page, rules)
    found: dict[tuple[BBox, ...], None] = {}
    for i, run in enumerate(wk.runs):
        for ti, t in enumerate(run.toks):
            if t == want[0]:
                for trail in _steps(wk, want, (i,), ti, 1):
                    found[tuple(wk.runs[j].box for j in trail)] = None
    return list(found)


def in_chunk_in_order(label: str, chunk_text: str) -> bool:
    """The label's words are a subsequence, in order, of the chunk's words."""
    want = norm(label).split()
    if not want:
        return False
    it = iter(norm(chunk_text).split())
    # ponytail: unbounded gap between words; existence is proven on the page, this only picks the citation
    return all(any(t == w for t in it) for w in want)


def wrapped_reason(
    page: Page | None, label: str, chunk_text: str, rules: WrapGeometry | None
) -> str | None:
    """None: verified by the wrapped path. Else why not: not_in_chunk or label_split_across_chunks.

    Only a label over SEVERAL runs is wrapped. One inside a single run is not: calling it wrapped made the
    reason `label_split_across_chunks`, which skips the page-text fallback that runs only for `not_in_chunk`,
    so the rule cost labels it should only add (owner ruling 2026-12-16, 7 of 79 documents lost content)."""
    if rules is None or page is None:
        return NOT_IN_CHUNK
    if not any(len(boxes) > 1 for boxes in wrapped_occurrences(page, label, rules)):
        return NOT_IN_CHUNK
    return None if in_chunk_in_order(label, chunk_text) else LABEL_SPLIT_ACROSS_CHUNKS
