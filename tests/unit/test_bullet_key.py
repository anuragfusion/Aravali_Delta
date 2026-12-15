"""A legend printed as coloured bullets, a one-line text key beside it, and cells that write the key's
"N/A" as "NA" (ADR 0065, the Penn National family). Abstract content only: no claim about any carrier.
"""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from core.chunking.document import analyse
from core.chunking.render import PageImage
from core.models.blocks import Page, Word
from tests.unit.pdf_builders import (
    COL_DX,
    COL_X0,
    GREEN,
    RED,
    ROW_DY,
    ROW_Y0,
    doc,
    text_page,
    word,
)

pytestmark = pytest.mark.unit

ROWS = ["Row 1", "Row 2", "Row 3", "Row 4"]
COLS = ["Column A", "Column B", "Column C"]
BULLET = "•"
GREYISH = "8f9a70"  # its channels spread 42: under the colour floor of a mark (marks.MIN_CHROMA)
AMBER = "e6a04c"
WHITE = "ffffff"
BLUE = "3366cc"


def bullet_line(label: str, colour: str, y: float) -> Word:
    return word(f"{BULLET} {label}", 420.0, y, 200.0, 9.0, colour=colour)


KEY = [
    bullet_line("Meaning one", GREYISH, 320.0),
    bullet_line("Meaning two", AMBER, 330.0),
    bullet_line("Meaning three", WHITE, 340.0),
]
NA_LINE = word("N/A: Not offered in this column", 420.0, 350.0, 200.0, 9.0)


def bullets(colours: dict[tuple[int, int], str]) -> dict[tuple[int, int], str]:
    return {cell: BULLET for cell in colours}


def all_cells(colour: str = GREYISH) -> dict[tuple[int, int], str]:
    return {(r, c): colour for r in range(4) for c in range(3)}


def by_cell(a):  # type: ignore[no-untyped-def]
    return {(s.row, s.col): s.meaning for _, ss in a.statements for s in ss}


def test_a_bullet_key_in_three_colours_gives_each_colour_its_meaning_whatever_its_chroma() -> None:
    colours = all_cells() | {(1, 1): AMBER, (2, 2): WHITE}
    p = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=KEY)
    got = by_cell(analyse(doc(p)))
    assert len(got) == 12
    assert got[(0, 0)] == "Meaning one" and got[(1, 1)] == "Meaning two"
    assert got[(2, 2)] == "Meaning three"


def test_a_bulleted_list_in_one_colour_is_not_a_key() -> None:
    key = [bullet_line(f"Item {i}", GREYISH, 320.0 + 10 * i) for i in range(3)]
    p = text_page(1, ROWS, COLS, bullets(all_cells()), glyph_colours=all_cells(), key=key)
    assert analyse(doc(p)).report.statements == 0


def test_a_bullet_in_a_colour_the_key_does_not_name_is_not_a_mark() -> None:
    colours = all_cells() | {(0, 0): BLUE}
    p = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=KEY)
    got = by_cell(analyse(doc(p)))
    assert len(got) == 11 and (0, 0) not in got


def test_greyish_bullets_are_no_marks_beside_a_swatch_legend_alone() -> None:
    swatches = {GREEN: "Meaning one", RED: "Meaning two"}
    p = text_page(1, ROWS, COLS, bullets(all_cells()), glyph_colours=all_cells(),
                  swatch_legend=swatches)  # fmt: skip
    assert analyse(doc(p)).report.statements == 0


def test_na_in_a_cell_is_the_keys_n_a_when_the_key_line_sits_beside_the_bullet_key() -> None:
    colours = all_cells()
    cells = bullets(colours) | {(3, 2): "NA"}
    p = text_page(1, ROWS, COLS, cells, glyph_colours=colours, key=[*KEY, NA_LINE])
    got = by_cell(analyse(doc(p)))
    assert len(got) == 12 and got[(3, 2)] == "Not offered in this column"


def test_na_is_no_mark_when_the_key_has_no_n_a() -> None:
    colours = all_cells()
    cells = bullets(colours) | {(3, 2): "NA"}
    p = text_page(1, ROWS, COLS, cells, glyph_colours=colours, key=KEY)
    got = by_cell(analyse(doc(p)))
    assert len(got) == 11 and (3, 2) not in got


def test_a_one_line_key_standing_alone_is_not_a_key() -> None:
    cells = {(r, c): "NA" for r in range(4) for c in range(3)}
    p = text_page(1, ROWS, COLS, cells, key=[NA_LINE])
    assert analyse(doc(p)).report.statements == 0


def _painted(p: Page, paint: dict[tuple[int, int], str]) -> PageImage:
    """Each cell's bullet drawn in a colour on a white page, 1 pixel = 1 point."""
    im = Image.new("RGB", (int(p.width), int(p.height)), "white")
    draw = ImageDraw.Draw(im)
    for (r, c), colour in paint.items():
        cx, cy = COL_X0 + COL_DX * c, ROW_Y0 + ROW_DY * r
        draw.ellipse((cx - 3, cy - 3, cx + 2, cy + 2), fill="#" + colour)
    return PageImage(im, p.width)


def test_the_render_check_accepts_a_keyed_bullet_whose_own_colour_shows() -> None:
    colours = all_cells() | {(1, 1): AMBER}
    p = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=KEY)
    a = analyse(doc(p), {1: _painted(p, colours)})
    assert len(by_cell(a)) == 12 and "render_disagrees" not in a.report.codes("error")


def test_the_render_check_rejects_a_keyed_bullet_the_page_shows_in_another_colour() -> None:
    colours = all_cells()
    p = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=KEY)
    a = analyse(doc(p), {1: _painted(p, colours | {(0, 0): BLUE})})
    assert "render_disagrees" in a.report.codes("error") and a.report.statements == 0


def test_the_key_lines_are_legend_text_not_table_words() -> None:
    colours = all_cells()
    p = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=[*KEY, NA_LINE])
    a = analyse(doc(p))
    m = a.matrices[0]
    assert m.legend is not None and len(m.legend.text_boxes) >= 4
    assert "unaccounted_text" not in a.report.codes("warn")


def test_a_page_without_its_own_key_uses_the_bullet_key_of_another_page() -> None:
    colours = all_cells()
    keyed = text_page(1, ROWS, COLS, bullets(colours), glyph_colours=colours, key=KEY)
    plain = replace(text_page(2, ROWS, COLS, bullets(colours), glyph_colours=colours), number=2)
    a = analyse(doc(plain, keyed))
    assert {m.page for m, ss in a.statements if len(ss) == 12} == {1, 2}
