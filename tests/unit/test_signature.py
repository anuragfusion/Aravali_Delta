"""Matching a cell mark to its page's own legend swatch by measured geometry (no model, no hint text)."""

from collections.abc import Sequence

from PIL import Image, ImageDraw

from core.chunking.render import PageImage
from core.chunking.signature import Signature, drawn_signature, glyph_signature, match_swatch
from core.models.blocks import BBox

BLUE, RED = "0058a4", "d13239"


def drawn(ink: float, colour: str = BLUE) -> Signature:
    return Signature(None, colour, ink)


SWATCHES = [drawn(0.7), drawn(0.45), drawn(0.25)]


def nearest_swatch(
    swatches: Sequence[Signature], mark: Signature, band: float | None = None
) -> int | None:
    return match_swatch(
        swatches, mark, band
    ).index  # the index only (the wrapper left core, ADR 0056)


def test_one_glyph_in_three_colours_gives_three_signatures() -> None:
    sigs = {glyph_signature("■", c) for c in ("41ad49", "d13239", "007ac2")}
    assert len(sigs) == 3
    assert glyph_signature("■", "41AD49") == glyph_signature("■", "41ad49")


def test_a_drawn_mark_matches_the_nearest_swatch_of_its_own_page_by_ink() -> None:
    assert [nearest_swatch(SWATCHES, drawn(i)) for i in (0.66, 0.5, 0.2)] == [0, 1, 2]


def test_a_drawn_mark_never_matches_a_swatch_of_another_colour() -> None:
    assert nearest_swatch(SWATCHES, drawn(0.7, RED)) is None


def test_a_mark_equally_near_two_swatches_matches_none() -> None:
    assert nearest_swatch([drawn(0.75), drawn(0.25)], drawn(0.5)) is None


def test_a_mark_far_from_every_swatch_matches_none() -> None:
    assert nearest_swatch(SWATCHES, drawn(0.95)) is None  # 0.25 away; half the gap is 0.1


def test_a_glyph_mark_matches_only_the_same_glyph_and_colour() -> None:
    swatches = [glyph_signature("", "41ad49"), glyph_signature("Y", None), drawn(0.7)]
    assert nearest_swatch(swatches, glyph_signature("", "41ad49")) == 0
    assert nearest_swatch(swatches, glyph_signature("Y", None)) == 1
    assert nearest_swatch(swatches, glyph_signature("", "d13239")) is None
    assert nearest_swatch(swatches, glyph_signature("N", None)) is None
    assert (
        nearest_swatch(swatches, drawn(0.7), band=0.1) == 2
    )  # a drawn mark never matches a glyph swatch


def test_no_numeric_constant_decides_a_match() -> None:
    marks = [0.66, 0.5, 0.2, 0.95, 0.58]
    for k in (1.0, 0.5, 0.1):
        sw = [drawn(v * k) for v in (0.7, 0.45, 0.25)]
        assert [nearest_swatch(sw, drawn(m * k)) for m in marks] == [0, 1, 2, None, None]


def test_a_half_circle_is_not_matched_to_a_lone_filled_swatch() -> None:
    assert nearest_swatch([drawn(0.68)], drawn(0.48), band=0.1) is None
    assert nearest_swatch([drawn(0.68)], drawn(0.72), band=0.1) == 0


def test_same_colour_but_ink_outside_the_band_is_unknown_with_a_reason() -> None:
    got = match_swatch([drawn(0.3)], drawn(0.9), band=0.1)
    assert (got.index, got.reason) == (None, "ink_outside_band")


def test_with_no_band_set_a_lone_swatch_matches_no_drawn_mark() -> None:
    got = match_swatch([drawn(0.3)], drawn(0.3))
    assert (got.index, got.reason) == (None, "no_band")


def test_a_colour_that_is_close_but_not_equal_is_counted_and_never_matched() -> None:
    got = match_swatch([drawn(0.7, "0058a4")], drawn(0.7, "0058a5"), band=0.5)
    assert got.index is None and got.reason == "no_same_colour"
    assert got.near_miss is not None and 0 < got.near_miss < 2


def test_ink_share_is_the_same_value_the_signature_uses() -> None:
    im = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(im).rectangle((10, 10, 16, 19), fill="#" + BLUE)
    img, box = PageImage(im, 100.0), BBox(10, 10, 20, 20)
    assert drawn_signature(img, box, BLUE).ink == img.ink_share(box)


def test_drawn_signature_reads_ink_share_from_the_render() -> None:
    im = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(im).rectangle((10, 10, 16, 19), fill="#" + BLUE)  # 7 of 10 columns
    sig = drawn_signature(PageImage(im, 100.0), BBox(10, 10, 20, 20), BLUE)
    assert sig.glyph is None and sig.colour == BLUE and sig.ink is not None
    assert abs(sig.ink - 0.7) < 0.01
