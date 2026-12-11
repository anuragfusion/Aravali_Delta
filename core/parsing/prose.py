"""Prose layout (ADR 0050): the text outside every table, as sections of paragraphs under the heading
above them. Pure; imports nothing from core.chunking, which turns the sections into chunks. A section is
cut where a heading line starts a new one and at every page break, so its citation page is exact.
"""

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from core.models.blocks import BBox, Page, ProseSection, Word
from core.parsing.params import PARAMS, LayoutParams

# These change chunk output for the same bytes. Each moves into the layout parameters pinned to the
# chunker version when its rule moves onto the document profile (ADR 0051), not before.
_BODY = 1.25  # a line this much taller than the body text starts a new section
_HEADING_MAX = 120  # a heading is shorter than this, one line or a joined stack of them (F3b)
_LINE_TOL = 3.0  # points: words whose centres sit this close vertically share a line
# A line closer than this share of its height below the last one continues the paragraph.
_PARA_GAP = 0.6


@dataclass
class TextLine:
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in sorted(self.words, key=lambda w: w.box.x0))

    @property
    def top(self) -> float:
        return min(w.box.y0 for w in self.words)

    @property
    def height(self) -> float:
        return max(w.box.h for w in self.words)


def text_lines(words: Sequence[Word]) -> list[TextLine]:
    out: list[TextLine] = []
    for w in sorted(words, key=lambda w: (w.box.cy, w.box.x0)):
        if out and abs(out[-1].words[0].box.cy - w.box.cy) <= _LINE_TOL:
            out[-1].words.append(w)
        else:
            out.append(TextLine([w]))
    return out


def _split_heading(ln: TextLine, body: float) -> tuple[str, list[str]]:
    """A heading line can carry the first item beside it (a label column and a value column on one
    baseline): the heading is the words in the heading's size, the rest is the text's first line."""
    tall = [w for w in ln.words if w.box.h >= _BODY * body]
    rest = [w for w in ln.words if w.box.h < _BODY * body]
    return TextLine(tall).text, [TextLine(rest).text] if rest else []


def _is_label(ln: TextLine, body: float) -> bool:
    """A form field (ADR 0050, D2): a heading-size label ending in a colon with its value on the same
    baseline ("TERRITORY: Nationwide") is content, not a heading. A label without a colon beside its
    first item ("NOT IN SCOPE" beside a class) still heads its list, as since c7."""
    head, rest = _split_heading(ln, body)
    return bool(rest) and head.rstrip().endswith(":")


def is_level(w: Word, p: LayoutParams = PARAMS) -> bool:
    """Horizontal text, or slanted type on a level line (ADR 0050, F6). LiteParse reports the slant of
    italic type as a rotation (Berkshire's 10-degree paragraphs). A run truly turned by an angle under
    45 degrees always has a box taller than its width times tan(angle); a box far flatter than that is
    a level line. A short slanted word cannot be told from a turn and stays out, as before."""
    if w.rotation == 0.0:
        return True
    angle = abs((w.rotation + 180.0) % 360.0 - 180.0)  # 350 and -10 are both 10 from level
    if angle >= p.slant_max_degrees:
        return False
    return w.box.h < p.slant_box_share * w.box.w * math.tan(math.radians(angle))


def prose_words(page: Page, boxes: Sequence[BBox]) -> list[Word]:
    """The runs prose reads: level words (horizontal or slanted type) outside every table and legend
    area, in page order. Page furniture is among them (core/parsing/furniture.py decides which)."""
    return [
        w
        for w in page.words
        if is_level(w)
        and not any(b.x0 <= w.box.cx <= b.x1 and b.y0 <= w.box.cy <= b.y1 for b in boxes)
    ]


def _median_height(lines: Sequence[TextLine]) -> float:
    return sorted(ln.height for ln in lines)[len(lines) // 2]


def _widest_gap(ln: TextLine) -> tuple[float, float, float] | None:
    """(width, left edge, right edge) of the widest gap between two words on the line."""
    ws = sorted(ln.words, key=lambda w: w.box.x0)
    gaps = [(b.box.x0 - a.box.x1, a.box.x1, b.box.x0) for a, b in zip(ws, ws[1:], strict=False)]
    return max(gaps) if gaps else None


def _gutter(lines: Sequence[TextLine], body: float) -> float | None:
    """The x inside the wide gaps of the most lines (F4), if enough lines share it. A heading-size line
    is no evidence: a title spaced across the page is not two columns."""
    spans = []
    for ln in lines:
        g = _widest_gap(ln)
        if ln.height < _BODY * body and g and g[0] > PARAMS.column_gap_heights * ln.height:
            spans.append((g[1], g[2]))
    if len(spans) < PARAMS.column_min_lines:
        return None
    xs = sorted({round((a + b) / 2) for a, b in spans})
    best = max(xs, key=lambda x: sum(a < x < b for a, b in spans))
    return float(best) if sum(a < best < b for a, b in spans) >= PARAMS.column_min_lines else None


def _read_region(region: list[TextLine], gx: float) -> list[TextLine]:
    """A run of lines no word crosses at the gutter: left column, then right, when both read as
    paragraphs. A form of short labels and their values is left as it is, label beside value."""
    left = [w for ln in region for w in ln.words if w.box.cx < gx]
    right = [w for ln in region for w in ln.words if w.box.cx >= gx]
    both = sum(1 for ln in region if {w.box.cx < gx for w in ln.words} == {True, False})
    lc, rc = text_lines(left), text_lines(right)
    if both < PARAMS.column_min_lines or not lc or not rc:
        return region
    wide = min(statistics.median(len(x.text) for x in side) for side in (lc, rc))
    return lc + rc if wide >= PARAMS.column_min_chars else region


def _column_order(lines: list[TextLine]) -> list[TextLine]:
    """Reading order for a page of lines grouped straight across (F4, ADR 0050): each column region is
    read left column first. A line that crosses the gutter or is heading-size stays where it is and
    ends the region, so titles and full-width text keep their place."""
    body = _median_height(lines)
    gx = _gutter(lines, body)
    if gx is None:
        return lines
    out: list[TextLine] = []
    region: list[TextLine] = []
    for ln in lines:
        if ln.height >= _BODY * body or any(w.box.x0 < gx < w.box.x1 for w in ln.words):
            out += _read_region(region, gx) + [ln]
            region = []
        else:
            region.append(ln)
    return out + _read_region(region, gx)


@dataclass
class _Sections:
    """Sections on their way out: the heading in force and the text gathered under it."""

    out: list[ProseSection] = field(default_factory=list)
    heading: str = "Document"
    paras: list[str] = field(default_factory=list)
    start: int = 1  # the page the current heading's text began on (the citation page)
    joinable: bool = False  # no text since the last heading line: the next one joins it (F3a)
    spill: bool = False  # inside a stack too long to be a heading: its lines are text (F3b)

    def close(self) -> None:
        if self.paras:
            self.out.append(ProseSection(self.heading, tuple(self.paras), self.start))
        self.paras = []

    def heading_line(self, ln: TextLine, body: float, page: int) -> None:
        head, rest = _split_heading(ln, body)
        if self.spill:  # the rest of an overlong stack is text, not new headings
            self.paras.append(ln.text)
        elif self.joinable and len(self.heading) + 1 + len(head) >= _HEADING_MAX:
            self.paras, self.start, self.joinable, self.spill = [ln.text], page, False, True
        else:
            if self.joinable:  # stacked heading lines are one heading; the one above is kept
                self.heading = f"{self.heading} {head}"
            else:
                self.close()
                self.heading = head
            self.paras, self.start, self.joinable = rest, page, not rest

    def text_line(self, ln: TextLine, page: int, continues: bool) -> None:
        if continues:
            self.paras[-1] += " " + ln.text
        else:
            if not self.paras:
                self.start = page
            self.paras.append(ln.text)
        self.joinable = self.spill = False


def prose_sections(
    pages: Sequence[Page],
    boxes: Mapping[int, Sequence[BBox]],
    furniture: Mapping[int, frozenset[Word]],
) -> list[ProseSection]:
    """`boxes` are the table and legend areas per page number; `furniture` the runs left out of each
    page's prose (core/parsing/furniture.py)."""
    s = _Sections()
    for page in pages:
        if s.paras:  # a section never spans a page break
            s.close()
        out = furniture.get(page.number, frozenset())
        lines = text_lines(
            [w for w in prose_words(page, boxes.get(page.number, ())) if w not in out]
        )
        if not lines:
            continue
        lines = _column_order(lines)
        body = _median_height(lines)
        prev_bottom = lines[0].top
        for ln in lines:
            tall = ln.height >= _BODY * body and len(ln.text) < _HEADING_MAX
            if tall and not _is_label(ln, body):
                s.heading_line(ln, body, page.number)
            else:
                gap = ln.top - prev_bottom  # a column jump goes up the page: a new paragraph
                near = bool(s.paras) and -ln.height <= gap <= _PARA_GAP * ln.height
                s.text_line(ln, page.number, near)
            prev_bottom = ln.top + ln.height
    s.close()
    return s.out
