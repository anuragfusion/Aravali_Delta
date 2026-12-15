"""A cell that prints a word beside its mark is not read (owner ruling 2026-12-16, ADR 0065).

Penn National prints "NA" over "BOP" in two cells of its BOP column. The word may change what the mark
means ("not as a BOP"? "see the BOP guide"?), and no key says which, so the cell gives no statement. It
stays placed (the mark accounting is unchanged), its printed words go into the row's note so search still
finds them, and the table is read as before. A glyph sitting ON a mark is a modifier, not such a word.
"""

import re
import statistics
from dataclasses import replace

from core.models.blocks import BBox, Page, Word
from core.models.tables import Finding, Matrix

_TEXT = re.compile(r"[A-Za-z0-9]")
_SAMPLE = 4


def _row_bands(m: Matrix) -> list[tuple[float, float]]:
    cys = [r.cy for r in m.rows]
    gaps = [b - a for a, b in zip(cys, cys[1:], strict=False)]
    half = statistics.median(gaps) / 2 if gaps else (m.box.y1 - m.box.y0) / 2
    edges = [(a + b) / 2 for a, b in zip(cys, cys[1:], strict=False)]
    return [(edges[i - 1] if i else cy - half, edges[i] if i < len(edges) else cy + half)
            for i, cy in enumerate(cys)]  # fmt: skip


def _cell_box(m: Matrix, band: tuple[float, float], col: int, half: float) -> BBox:
    return BBox(m.col_x[col] - half, band[0], m.col_x[col] + half, band[1])


def _inside(box: BBox, w: Word) -> bool:
    return box.x0 <= w.box.cx <= box.x1 and box.y0 <= w.box.cy <= box.y1


def unread_cells(m: Matrix, page: Page) -> Matrix:
    """The matrix with every cell that holds another word marked unread, its words in the row's note."""
    if len(m.col_x) < 2 or not m.rows or not m.cells:
        return m
    half = statistics.median(b - a for a, b in zip(m.col_x, m.col_x[1:], strict=False)) / 2
    bands = _row_bands(m)
    words = [w for w in page.words if w.rotation == 0.0 and _TEXT.search(w.text)]
    unread: list[tuple[int, int]] = []
    notes: dict[int, list[str]] = {}
    extra: list[Word] = []
    for c in m.cells:
        box = _cell_box(m, bands[c.row], c.col, half)
        here = [w for w in words if _inside(box, w)]
        other = [w for w in here if not w.box.overlaps(c.mark.box)]
        if not other:
            continue
        unread.append((c.row, c.col))
        printed = " ".join(w.text.strip() for w in sorted(here, key=lambda w: (w.box.y0, w.box.x0)))
        notes.setdefault(c.row, []).append(f"{m.columns[c.col]}: {printed}")
        extra += other
    if not unread:
        return m
    rows = tuple(
        replace(r, note="; ".join(x for x in (r.note, *notes[r.index]) if x))
        if r.index in notes
        else r
        for r in m.rows
    )
    where = "; ".join(f"{m.rows[r].label} / {m.columns[c]}" for r, c in unread[:_SAMPLE])
    found = Finding("warn", "cell_text_unread",
                    f"{len(unread)} cells print a word beside their mark and were not read: {where}", m.page)  # fmt: skip
    return replace(m, rows=rows, unread=tuple(unread), accounted=(*m.accounted, *extra),
                   findings=[*m.findings, found])  # fmt: skip
