from PIL import Image, ImageDraw

from core.enrichment.grid_rows import CellMeaning
from core.models.blocks import BBox
from ops.mark_crops import colour_of, examples, groups_of, mark_pixels, pixel_box

GROUP = "mark drawn 00aa00 ink 5"


def _cell(size: int, wording: str | None = GROUP) -> CellMeaning:
    ev = (("cell_box", "10.0,20.0,30.0,40.0"), ("size", str(size)))
    return CellMeaning("Row", "Col", wording, "ok", False, ev)


def _size(_key: str, e: tuple[int, CellMeaning]) -> int:
    return int(dict(e[1].evidence)["size"])


def test_examples_spread_from_the_smallest_to_the_largest_mark() -> None:
    cells = {1: [_cell(52), _cell(48), _cell(55)], 2: [_cell(50), _cell(47)]}
    got = examples(groups_of(cells), _size, 3)[GROUP]
    assert [_size(GROUP, e) for e in got] == [47, 50, 55]


def test_a_group_smaller_than_asked_shows_every_cell_once() -> None:
    got = examples(groups_of({1: [_cell(5), _cell(4)]}), _size, 3)[GROUP]
    assert [_size(GROUP, e) for e in got] == [4, 5]


def test_text_cells_and_unread_cells_get_no_picture() -> None:
    cells = {1: [_cell(5, wording="Target"), _cell(5, wording=None), _cell(5)]}
    assert {k: len(v) for k, v in groups_of(cells).items()} == {GROUP: 1}


def test_the_colour_comes_from_a_glyph_key_and_a_drawn_key_and_none_means_no_colour() -> None:
    assert colour_of("mark glyph u2022 aa0000") == "aa0000"
    assert colour_of("mark glyph u0041 u0042 aa0000") == "aa0000"
    assert colour_of(GROUP) == "00aa00"
    assert colour_of("mark glyph u002b none") is None


def test_a_hollow_mark_shows_far_fewer_pixels_of_its_colour_than_a_filled_one() -> None:
    page = Image.new("RGB", (60, 20), "white")
    draw = ImageDraw.Draw(page)
    draw.ellipse((2, 2, 18, 18), fill=(255, 0, 0))  # filled
    draw.ellipse((22, 2, 38, 18), outline=(255, 0, 0))  # hollow
    draw.ellipse((42, 2, 58, 18), fill=(0, 0, 255))  # another colour
    filled, hollow = (
        mark_pixels(page, (0, 0, 20, 20), "ff0000"),
        mark_pixels(page, (20, 0, 40, 20), "ff0000"),
    )
    assert filled > 3 * hollow > 0
    assert mark_pixels(page, (40, 0, 60, 20), "ff0000") == 0


def test_a_mark_with_no_colour_counts_its_dark_pixels() -> None:
    page = Image.new("RGB", (20, 20), "white")
    ImageDraw.Draw(page).line((10, 2, 10, 18), fill=(0, 0, 0), width=2)
    assert mark_pixels(page, (0, 0, 20, 20), None) > 0
    assert mark_pixels(page, (0, 0, 20, 20), "000000") > 0


def test_the_crop_is_the_cell_padded_and_scaled_to_pixels_never_off_the_page() -> None:
    assert pixel_box(BBox(10, 20, 30, 40), 2.0, pad=5) == (10, 30, 70, 90)
    assert pixel_box(BBox(2, 1, 30, 40), 2.0, pad=5)[:2] == (0, 0)
