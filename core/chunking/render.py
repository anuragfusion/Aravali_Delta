"""Check the parse against the RENDERED page.

The vector data says what a shape is filled with; the page shows what a reader sees. They can
differ: Chubb lays an image over some squares, so the vector says green where a reader sees orange,
and no consistency check on the vector data can notice. What the page shows wins (ADR 0016), the
difference is reported, and a colour the legend does not define quarantines the table.

The same pixels recover a symbol drawn as an image (Chubb's "+"): a dark mark on a coloured square.
"""

import io
import math
from dataclasses import replace

from PIL import Image

from core.chunking.legend import shares_colour
from core.chunking.marks import BULLETS, same_colour
from core.models.blocks import BBox
from core.models.tables import Cell, Finding, Mark, Matrix
from core.parsing.params import PARAMS

TOLERANCE = 45  # per channel: anti-aliasing and scaling blend edge pixels
CHROMA = 60  # a pixel counts as coloured when its channels spread at least this much
DARK = 90  # a pixel counts as dark when every channel is below this
# VERIFY: that a dark mark covering 4%+ of a coloured square is the legend's one glyph (calibrated on
# Chubb's "+": 585 cells at 0%, 9 at 10-14%). Other carriers' symbols are unmeasured (docs/verify.md).
GLYPH_SHARE = 0.04  # share of a mark's pixels that are dark for a symbol to be drawn on it
_SAMPLE = 4
_MIN_PIXELS = 4  # fewer pixels of a colour than this is not a mark to read a fill from


class PageImage:
    """A rendered page. Coordinates in, points; pixels inside."""

    def __init__(self, image: Image.Image, page_width: float) -> None:
        self._im = image.convert("RGB")
        self._scale = image.width / page_width

    @classmethod
    def from_png(cls, png: bytes, page_width: float) -> "PageImage":
        return cls(Image.open(io.BytesIO(png)), page_width)

    def _pixels(self, box: BBox) -> list[tuple[int, int, int]]:
        s = self._scale
        crop = self._im.crop(
            (int(box.x0 * s), int(box.y0 * s), math.ceil(box.x1 * s), math.ceil(box.y1 * s))
        )
        raw = crop.tobytes()
        return list(zip(raw[0::3], raw[1::3], raw[2::3], strict=True))

    def colour_at(self, box: BBox) -> str | None:
        """The colour of the mark inside `box` ('rrggbb'), or None if nothing coloured is there."""
        px = [p for p in self._pixels(box) if max(p) - min(p) >= CHROMA]
        if not px:
            return None
        mid = [sorted(p[i] for p in px)[len(px) // 2] for i in range(3)]
        return "".join(f"{v:02x}" for v in mid)

    def has_colour(self, box: BBox, colour: str) -> bool:
        """`colour` itself shows inside `box`: at least _MIN_PIXELS pixels within TOLERANCE of it.
        For a mark whose colour a key defines however grey or white it is (ADR 0065), where the
        chroma test of `colour_at` would see nothing."""
        want = (int(colour[0:2], 16), int(colour[2:4], 16), int(colour[4:6], 16))
        near = sum(
            1
            for p in self._pixels(box)
            if all(abs(a - b) <= TOLERANCE for a, b in zip(p, want, strict=True))
        )
        return near >= _MIN_PIXELS

    def dark_fraction(self, box: BBox) -> float:
        px = self._pixels(box)
        return sum(1 for p in px if max(p) < DARK) / len(px) if px else 0.0

    def hollow_at(self, box: BBox, colour: str) -> bool | None:
        """A ring (True) or a filled mark (False) of `colour` inside `box`. The middle third of the
        colour's own extent shows the background in a ring and the colour in a dot. None when the colour
        is not there or the middle is neither (ADR 0061)."""
        s = self._scale
        crop = self._im.crop(
            (int(box.x0 * s), int(box.y0 * s), math.ceil(box.x1 * s), math.ceil(box.y1 * s))
        )
        want = (int(colour[0:2], 16), int(colour[2:4], 16), int(colour[4:6], 16))
        raw = crop.tobytes()
        on = [
            all(abs(a - b) <= TOLERANCE for a, b in zip(p, want, strict=True))
            for p in zip(raw[0::3], raw[1::3], raw[2::3], strict=True)
        ]
        pts = [(i % crop.width, i // crop.width) for i, hit in enumerate(on) if hit]
        if len(pts) < _MIN_PIXELS:
            return None
        (x0, x1), (y0, y1) = [(min(v), max(v)) for v in zip(*pts, strict=True)]
        dx, dy = (x1 - x0 + 1) / 3, (y1 - y0 + 1) / 3
        xs = range(math.floor(x0 + dx), math.ceil(x1 + 1 - dx))
        inner = [
            on[y * crop.width + x]
            for y in range(math.floor(y0 + dy), math.ceil(y1 + 1 - dy))
            for x in xs
        ]
        share = sum(inner) / len(inner) if inner else 0.0
        if share <= PARAMS.ring_centre_max:
            return True
        return False if share >= PARAMS.dot_centre_min else None


def _label(m: Matrix, cell: Cell) -> str:
    return f"{m.rows[cell.row].label} / {m.columns[cell.col]}"


def _legend_colour(m: Matrix, seen: str) -> str | None:
    if m.legend is None:
        return None
    return next(
        (e.colour for e in m.legend.entries if same_colour(seen, e.colour, TOLERANCE)), None
    )


def _keyed_bullet(m: Matrix, mark: Mark) -> bool:
    """A bullet whose colour the legend's bullet key defines (ADR 0065)."""
    return bool(
        m.legend
        and mark.symbol in BULLETS
        and any(e.symbol == mark.symbol and e.colour for e in m.legend.entries)
    )


def _glyph_label(m: Matrix) -> str | None:
    """The one glyph the legend defines. With two or more it would be a guess, so None."""
    return m.legend.glyphs[0][1] if m.legend and len(m.legend.glyphs) == 1 else None


def verify_render(m: Matrix, img: PageImage) -> Matrix:
    glyph = _glyph_label(m)
    cells: list[Cell] = []
    over: list[str] = []
    bad: list[str] = []
    for c in m.cells:
        mark = c.mark
        if not mark.colour:  # a symbol read from a key has no colour to verify
            cells.append(c)
            continue
        if _keyed_bullet(m, mark):  # ADR 0065: its own colour must show, however grey or white
            if not img.has_colour(mark.box, mark.colour):
                bad.append(_label(m, c))
            cells.append(c)
            continue
        seen = img.colour_at(mark.box)
        if seen is None:
            bad.append(_label(m, c))
        elif not same_colour(seen, mark.colour, TOLERANCE):
            real = _legend_colour(m, seen)
            if real is None:
                bad.append(_label(m, c))
            else:
                over.append(_label(m, c))
                mark = replace(mark, colour=real)
        mods = c.modifiers
        if glyph and glyph not in mods and img.dark_fraction(mark.box) >= GLYPH_SHARE:
            mods = (*mods, glyph)
        cells.append(replace(c, mark=mark, modifiers=mods))
    _report(m, len(m.cells) - len(over) - len(bad), over, bad)
    return replace(m, cells=tuple(cells))


def _report(m: Matrix, agreed: int, over: list[str], bad: list[str]) -> None:
    pg = m.page
    if bad:
        m.findings.append(
            Finding(
                "error",
                "render_disagrees",
                f"{len(bad)} marks show nothing, or a colour the legend does not define, on the rendered page: {'; '.join(bad[:_SAMPLE])}",
                pg,
            )
        )
    if over:
        m.findings.append(
            Finding(
                "warn",
                "render_override",
                f"{len(over)} marks are one colour in the vector data and another on the page; the page's colour was used: {'; '.join(over[:_SAMPLE])}",
                pg,
            )
        )
    m.findings.append(
        Finding(
            "info",
            "render_checked",
            f"{agreed} of {len(m.cells)} marks agree with the rendered page",
            pg,
        )
    )


def read_fills(m: Matrix, img: PageImage, legend_img: PageImage | None) -> Matrix:
    """Where two legend swatches share a colour (a ring and a dot, ADR 0061), each of those swatches'
    fill is read from the legend's page and each mark of that colour from its own page; the legend's
    `entry_for` then matches them. Without the legend's page nothing is read, and those marks stay
    without a meaning (the table is quarantined), never given the first swatch's."""
    lg = m.legend
    if lg is None or legend_img is None:
        return m
    shared = [e for e in lg.entries if e.colour and shares_colour(lg, e.colour)]
    if not shared:
        return m
    entries = tuple(
        replace(e, hollow=legend_img.hollow_at(e.box, e.colour)) if e in shared else e
        for e in lg.entries
    )
    cells = tuple(
        replace(c, mark=replace(c.mark, hollow=img.hollow_at(c.mark.box, c.mark.colour)))
        if c.mark.colour and shares_colour(lg, c.mark.colour)
        else c
        for c in m.cells
    )
    read = [c.mark.hollow for c, old in zip(cells, m.cells, strict=True) if c is not old]
    m.findings.append(
        Finding(
            "info",
            "fill_read",
            f"{len(read)} marks share their colour with two legend swatches: {read.count(False)} filled, {read.count(True)} rings, {read.count(None)} not plain",
            m.page,
        )
    )
    return replace(m, legend=replace(lg, entries=entries), cells=cells)
