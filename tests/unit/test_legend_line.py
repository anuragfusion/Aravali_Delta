"""A legend printed on ONE line, and two swatches of one colour (ADR 0061).

The layout: swatch, label, swatch, label ... with a short gap between a label and the next swatch, so a
label ran on to the end of the line. Two of the swatches share a colour and differ only in fill: a ring
and a dot. Which one a mark of that colour is can only be seen on the rendered page; without it, or when
the page does not show it plainly, the mark has no meaning and the table is quarantined: never a pick.
Abstract tables only: nothing here is a claim about any carrier (CLAUDE.md section 8).
"""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from core.chunking.document import Analysis, analyse
from core.chunking.render import PageImage
from core.models.blocks import BBox, Page, Word
from tests.unit.pdf_builders import BLUE, COLS, GREEN, RED, ROWS, doc, text_page

pytestmark = pytest.mark.unit
LEG_Y, SCALE = 400.0, 4  # the legend's line; pixels per point in the rendered page
DOT, RING, CELL = "●", "○", "⬤"  # legend dot, legend ring, and the table's own glyph (a third one)


def legend_line(entries: list[tuple[str, str, str]]) -> list[Word]:
    """swatch, label, swatch, label ...: 7 points from a swatch to its label, 10 to the next swatch."""
    out, x = [], 60.0
    for sym, colour, label in entries:
        out.append(Word(sym, BBox(x, LEG_Y, x + 8, LEG_Y + 12), colour=colour))
        width = 6.0 * len(label)
        out.append(Word(label, BBox(x + 15, LEG_Y, x + 15 + width, LEG_Y + 12), colour="000000"))
        x += 15 + width + 10
    return out


THREE = [(DOT, GREEN, "Meaning one"), (DOT, BLUE, "Meaning two"), (DOT, RED, "Meaning three")]
SHARED = [(DOT, GREEN, "Meaning one"), (RING, RED, "Meaning two"), (DOT, RED, "Meaning three")]
# rows 0-1 green, rows 2-3 red, every column
COLOURS = {(r, c): (GREEN if r < 2 else RED) for r in range(len(ROWS)) for c in range(len(COLS))}


def table(entries: list[tuple[str, str, str]]) -> Page:
    cells = {k: CELL for k in COLOURS}
    return text_page(1, ROWS, COLS, cells, glyph_colours=COLOURS, key=legend_line(entries))


def rendered(p: Page, cells: str = "dot", legend_ring: bool = True) -> PageImage:
    """Every coloured glyph drawn as a round mark centred in its box: a ring for the legend's ring
    (unless `legend_ring` is False), and the table's marks as `cells` ("dot" or "ring")."""
    im = Image.new("RGB", (int(p.width) * SCALE, int(p.height) * SCALE), "white")
    draw = ImageDraw.Draw(im)
    for w in p.words:
        if not w.colour or w.colour == "000000":
            continue
        ring = (w.text == RING and legend_ring) or (w.text == CELL and cells == "ring")
        d = min(w.box.w, w.box.h) * 0.8 * SCALE
        cx, cy = w.box.cx * SCALE, w.box.cy * SCALE
        xy = (cx - d / 2, cy - d / 2, cx + d / 2, cy + d / 2)
        if ring:
            draw.ellipse(xy, outline="#" + w.colour, width=SCALE)
        else:
            draw.ellipse(xy, fill="#" + w.colour)
    return PageImage(im, p.width)


def meanings(a: Analysis) -> dict[tuple[int, int], str]:
    return {(s.row, s.col): s.meaning for _, ss in a.statements for s in ss}


def test_a_label_ends_at_the_next_swatch_on_its_line() -> None:
    p = table(THREE)
    a = analyse(doc(p))
    assert a.report.codes("error") == [], a.report.codes("error")
    labels = {e.label for e in a.matrices[0].legend.entries if e.colour}  # type: ignore[union-attr]
    assert labels == {"Meaning one", "Meaning two", "Meaning three"}
    got = meanings(a)
    assert got[(0, 0)] == "Meaning one" and got[(3, 2)] == "Meaning three"


def test_two_swatches_of_one_colour_without_the_page_are_never_a_pick() -> None:
    a = analyse(doc(table(SHARED)))
    assert "colour_without_meaning" in a.report.codes("error")
    assert meanings(a) == {}  # the whole table is held, not the first red swatch's meaning


def test_a_filled_mark_takes_the_dot_and_a_ring_takes_the_ring() -> None:
    p = table(SHARED)
    dots = meanings(analyse(doc(p), {1: rendered(p, cells="dot")}))
    assert dots[(0, 0)] == "Meaning one"  # a colour only one swatch has is read as before
    assert dots[(2, 0)] == dots[(3, 2)] == "Meaning three"
    rings = meanings(analyse(doc(p), {1: rendered(p, cells="ring")}))
    assert rings[(2, 0)] == rings[(3, 2)] == "Meaning two"


def test_swatches_that_look_the_same_on_the_page_leave_the_marks_without_a_meaning() -> None:
    p = table(SHARED)
    a = analyse(doc(p), {1: rendered(p, legend_ring=False)})  # the ring is drawn filled too
    assert "colour_without_meaning" in a.report.codes("error")
    assert meanings(a) == {}


def test_a_mark_the_page_does_not_show_plainly_is_not_read() -> None:
    p = table(SHARED)
    img = rendered(p)
    blank = replace(p, words=tuple(w for w in p.words if w.text != CELL or w.box.cy < 200))
    # rows 2 and 3 (red) are not drawn at all: no fill can be read, and the render check says so
    a = analyse(doc(p), {1: rendered(blank)})
    assert "render_disagrees" in a.report.codes("error") and meanings(a) == {}
    assert meanings(analyse(doc(p), {1: img}))  # the same page drawn plainly is read


def test_the_fill_of_a_mark_is_read_from_its_own_pixels() -> None:
    im = Image.new("RGB", (400, 100), "white")
    draw = ImageDraw.Draw(im)
    draw.ellipse((10, 10, 50, 50), fill="#" + RED)
    draw.ellipse((110, 10, 150, 50), outline="#" + RED, width=4)
    img = PageImage(im, 400.0)
    assert img.hollow_at(BBox(5, 5, 55, 55), RED) is False
    assert img.hollow_at(BBox(105, 5, 155, 55), RED) is True
    assert img.hollow_at(BBox(205, 5, 255, 55), RED) is None  # nothing there
    assert img.hollow_at(BBox(5, 5, 55, 55), GREEN) is None  # not that colour
