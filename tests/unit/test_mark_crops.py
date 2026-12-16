from core.enrichment.grid_rows import CellMeaning
from core.models.blocks import BBox
from ops.mark_crops import counts, examples, ink_of, pixel_box

GROUP = "mark drawn 00aa00 ink 5"


def _cell(ink: str, label: str = "Row", wording: str | None = GROUP) -> CellMeaning:
    ev = (("cell_box", "10.0,20.0,30.0,40.0"), ("cell_signature", f"|00aa00|{ink}"))
    return CellMeaning(label, "Col", wording, "ok", False, ev)


def test_examples_spread_from_the_lowest_to_the_highest_ink() -> None:
    cells = {1: [_cell("0.52"), _cell("0.48"), _cell("0.55")], 2: [_cell("0.50"), _cell("0.47")]}
    got = examples(cells, 3)[GROUP]
    assert [ink_of(c) for _, c in got] == [0.47, 0.50, 0.55]


def test_a_group_smaller_than_asked_shows_every_cell_once() -> None:
    got = examples({1: [_cell("0.5"), _cell("0.4")]}, 3)[GROUP]
    assert [ink_of(c) for _, c in got] == [0.4, 0.5]


def test_text_cells_and_unread_cells_get_no_picture() -> None:
    cells = {1: [_cell("0.5", wording="Target"), _cell("0.5", wording=None), _cell("0.5")]}
    assert list(examples(cells, 3)) == [GROUP]
    assert counts(cells) == {GROUP: 1}


def test_a_glyph_cell_has_no_ink_and_sorts_first() -> None:
    assert (
        ink_of(CellMeaning("R", "C", GROUP, "ok", False, (("cell_signature", "•|aa0000|"),))) == 0.0
    )


def test_the_crop_is_the_cell_padded_and_scaled_to_pixels_never_off_the_page() -> None:
    assert pixel_box(BBox(10, 20, 30, 40), 2.0, pad=5) == (10, 30, 70, 90)
    assert pixel_box(BBox(2, 1, 30, 40), 2.0, pad=5)[:2] == (0, 0)
