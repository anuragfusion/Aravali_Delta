"""Synthetic pages for the table tests: an abstract symbol-coded matrix ("Row 1", "Column A"), drawn
with the same geometry a real guide has (labels left, headers above, coloured squares, a legend
strip below). NOT appetite content: nothing here is a claim about any carrier (CLAUDE.md section 8).
"""

from dataclasses import dataclass, field
from typing import Any

from core.models.blocks import BBox, Line, Page, ParsedDocument, Shape, Word

GREEN, RED, BLUE = "41ad49", "d13239", "007ac2"
LEGEND = {GREEN: "Meaning one", RED: "Meaning two", BLUE: "Meaning three"}
LABEL_X, COL_X0, COL_DX, ROW_Y0, ROW_DY = 60.0, 300.0, 30.0, 150.0, 30.0


def word(text: str, x: float, y: float, w: float = 60.0, h: float = 10.0, **kw: object) -> Word:
    return Word(text, BBox(x, y, x + w, y + h), **kw)  # type: ignore[arg-type]


def square(cx: float, cy: float, colour: str, size: float = 10.0) -> Shape:
    return Shape(BBox(cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2), colour, None)


@dataclass
class Spec:
    rows: list[str]
    cols: list[str]
    marks: dict[tuple[int, int], str]
    legend: dict[str, str] | None = field(default_factory=lambda: dict(LEGEND))
    caption: str = "Sample Table"
    rotated: bool = False
    headers: bool = True
    extra_words: list[Word] = field(default_factory=list)
    extra_shapes: list[Shape] = field(default_factory=list)
    glyph_cells: set[tuple[int, int]] = field(default_factory=set)
    legend_glyph: bool = False  # the legend defines '+', whether or not any cell carries it


def _header_words(s: Spec) -> list[Word]:
    if not s.headers:
        return []
    out = []
    for c, name in enumerate(s.cols):
        cx = COL_X0 + COL_DX * c
        if s.rotated:  # reads up and to the right from just above the column, like Chubb's
            out.append(Word(name, BBox(cx - 2, ROW_Y0 - 70, cx + 38, ROW_Y0 - 28), rotation=-46.0))
        else:
            out.append(word(name, cx - 12, ROW_Y0 - 40, 24.0))
    return out


def _legend(s: Spec, y: float) -> tuple[list[Word], list[Shape]]:
    words: list[Word] = []
    shapes: list[Shape] = []
    for i, (colour, label) in enumerate((s.legend or {}).items()):
        x = 60.0 + 160 * i
        shapes.append(square(x + 5, y + 5, colour))
        words.append(word(label, x + 16, y, 90.0))
    return words, shapes


def page(number: int, s: Spec) -> Page:
    words = [word(s.caption, LABEL_X, 60.0, 120.0, 22.0), *_header_words(s), *s.extra_words]
    shapes = list(s.extra_shapes)
    lines = []
    for r, label in enumerate(s.rows):
        y = ROW_Y0 + ROW_DY * r
        words.append(word(label, LABEL_X, y - 6, 80.0, 12.0, bold=True))
        lines.append(
            Line(LABEL_X - 5, y + ROW_DY / 2, COL_X0 + COL_DX * len(s.cols), y + ROW_DY / 2)
        )
    for (r, c), colour in s.marks.items():
        cx, cy = COL_X0 + COL_DX * c, ROW_Y0 + ROW_DY * r
        shapes.append(square(cx, cy, colour))
        if (r, c) in s.glyph_cells:
            words.append(word("+", cx - 3, cy - 6, 6.0, 12.0))
    if s.legend:
        lw, ls = _legend(s, ROW_Y0 + ROW_DY * len(s.rows) + 40)
        words += lw
        shapes += ls
        if s.glyph_cells or s.legend_glyph:
            gy = ROW_Y0 + ROW_DY * len(s.rows) + 40
            words += [word("+", 500, gy - 2, 8.0, 14.0), word("Extra meaning", 512, gy, 80.0)]
    return Page(number, 700.0, 800.0, tuple(words), tuple(shapes), tuple(lines))


def doc(*pages: Page) -> ParsedDocument:
    return ParsedDocument(pages, "synthetic", "0")


ROWS = ["Row 1", "Row 2", "Row 3", "Row 4"]
COLS = ["Column A", "Column B", "Column C"]


def base_marks() -> dict[tuple[int, int], str]:
    return {(r, c): GREEN for r in range(4) for c in range(3)}


def full_marks(colour: str = GREEN) -> dict[tuple[int, int], str]:
    return {(r, c): colour for r in range(len(ROWS)) for c in range(len(COLS))}


def rendered(
    p: Page,
    overrides: dict[tuple[int, int], str | None] | None = None,
    dark: set[tuple[int, int]] | None = None,
):  # type: ignore[no-untyped-def]
    """The page as an image would show it: every vector square painted, then `overrides` painted on
    top (a colour, or None for white), and a dark cross on the `dark` cells. 1 pixel = 1 point."""
    from PIL import Image, ImageDraw

    from core.chunking.render import PageImage

    im = Image.new("RGB", (int(p.width), int(p.height)), "white")
    draw = ImageDraw.Draw(im)
    for s in p.shapes:
        if s.fill:
            draw.rectangle((s.box.x0, s.box.y0, s.box.x1 - 1, s.box.y1 - 1), fill="#" + s.fill)

    def cell_box(r: int, c: int) -> tuple[float, float, float, float]:
        cx, cy = COL_X0 + COL_DX * c, ROW_Y0 + ROW_DY * r
        return cx - 5, cy - 5, cx + 5, cy + 5

    for (r, c), colour in (overrides or {}).items():
        x0, y0, x1, y1 = cell_box(r, c)
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill="#" + colour if colour else "white")
    for r, c in dark or ():
        x0, y0, x1, y1 = cell_box(r, c)
        draw.line((x0 + 1, (y0 + y1) / 2, x1 - 2, (y0 + y1) / 2), fill="black", width=2)
        draw.line(((x0 + x1) / 2, y0 + 1, (x0 + x1) / 2, y1 - 2), fill="black", width=2)
    return PageImage(im, p.width)


# ---- tables whose cells are TEXT (a symbol, a coloured glyph, a letter) and whose key is text -----


def text_page(
    number: int, rows: list[str], cols: list[str], cells: dict[tuple[int, int], str], **opt: Any
) -> Page:
    """Row labels left (plain), headers above, one word per populated cell, an optional text key,
    optional coloured swatch legend, optional bold group headings before given rows, and an optional
    notes column to the right with its own header. Same geometry as the shape builder."""
    key: list[Word] = opt.get("key") or []
    glyph_colours: dict[tuple[int, int], str] = opt.get("glyph_colours") or {}
    swatch_legend: dict[str, str] = opt.get("swatch_legend") or {}
    headings: dict[int, str] = opt.get("headings") or {}
    notes: dict[int, str] = opt.get("notes") or {}
    notes_header: str | None = opt.get("notes_header")
    words = [word("Sample Table", LABEL_X, 60.0, 120.0, 22.0)]
    shapes: list[Shape] = []
    for c, name in enumerate(cols):
        words.append(word(name, COL_X0 + COL_DX * c - 12, ROW_Y0 - 40, 24.0))
    if notes_header:
        words.append(word(notes_header, COL_X0 + COL_DX * len(cols) + 20, ROW_Y0 - 40, 70.0))
    for r, label in enumerate(rows):
        y = ROW_Y0 + ROW_DY * r
        if r in headings:
            words.append(word(headings[r], LABEL_X - 8, y - 20, 150.0, 10.0, bold=True))
        words.append(word(label, LABEL_X, y - 6, 80.0, 12.0))
        if r in notes:
            words.append(word(notes[r], COL_X0 + COL_DX * len(cols) + 20, y - 6, 120.0, 10.0))
    for (r, c), text in cells.items():
        cx, cy = COL_X0 + COL_DX * c, ROW_Y0 + ROW_DY * r
        colour = glyph_colours.get((r, c))
        words.append(Word(text, BBox(cx - 3, cy - 5, cx + 3, cy + 5), colour=colour))
    gy = ROW_Y0 + ROW_DY * len(rows) + 40
    words += key
    if swatch_legend:
        for i, (colour, label) in enumerate(swatch_legend.items()):
            x = 60.0 + 160 * i
            shapes.append(square(x + 5, gy + 5, colour))
            words.append(word(label, x + 16, gy, 90.0))
    return Page(number, 700.0, 800.0, tuple(words), tuple(shapes), ())


def key_line(text: str, y: float = 400.0, x: float = 60.0) -> Word:
    return word(text, x, y, 300.0)
