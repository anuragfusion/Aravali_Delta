"""A grid cell's mark matched to its page's own key (ADR 0055, P4b B2).

Synthetic geometry and fictitious wordings ("Meaning one"); nothing here is a claim about a carrier.
"""

from PIL import Image, ImageDraw

from core.chunking import cell_match as cm
from core.chunking.cell_match import (
    COLOURS_SHARED,
    NO_BAND,
    OUTSIDE_BAND,
    UNMEASURABLE,
    match_cell,
    render_checked,
    snap_colour,
)
from core.chunking.page_key import Key, PageKeys
from core.chunking.render import PageImage
from core.chunking.signature import Signature, glyph_signature, match_swatch
from core.models.blocks import BBox
from core.models.tables import Mark

BLUE, RED, GREEN, GREY = "0058a4", "d13239", "41ad49", "808080"
BAND, EDGE = 0.17, 0.02


def drawn(ink: float, colour: str = BLUE) -> Signature:
    return Signature(None, colour, ink)


def keys(*sigs: Signature) -> PageKeys:
    names = ["Meaning one", "Meaning two", "Meaning three"]
    return PageKeys(tuple(Key(names[i], s, "swatch") for i, s in enumerate(sigs)))


def cell(ink: float, colour: str = BLUE, painted: str | None = None) -> tuple[PageImage, Mark]:
    """A 10 x 10 drawn mark at (10, 10) whose vector colour is `colour`, painted on the render in
    `painted` (default the same), filling `ink` of its box's width."""
    im = Image.new("RGB", (1000, 1000), "white")  # 10 pixels a point: ink to 0.01
    if ink > 0:
        fill = "#" + (painted or colour)
        ImageDraw.Draw(im).rectangle((100, 100, 100 + round(100 * ink) - 1, 199), fill=fill)
    return PageImage(im, 100.0), Mark(BBox(10, 10, 20, 20), colour, 1)


def test_cell_matches_nearest_same_colour_swatch_by_ink() -> None:
    page = keys(drawn(0.7), drawn(0.5), drawn(0.2))
    for ink, want in ((0.7, "Meaning one"), (0.5, "Meaning two"), (0.3, "Meaning three")):
        img, mark = cell(ink)
        got = match_cell(img, mark, page, BAND, EDGE)
        assert (got.wording, got.reason) == (want, "ok"), ink
    img, mark = cell(0.7, RED)
    assert match_cell(img, mark, page, BAND, EDGE).wording is None  # another colour, no key


def test_render_colour_used_only_when_nearer_other_swatch() -> None:
    sw = [drawn(0.7, BLUE), drawn(0.7, RED)]
    img, mark = cell(1.0, BLUE, painted=RED)  # the page shows red over a blue vector square
    assert render_checked(img, mark, drawn(1.0, BLUE), sw).colour == RED
    img, mark = cell(1.0, BLUE, painted="1060b0")  # a little off, but still nearest its own colour
    assert render_checked(img, mark, drawn(1.0, BLUE), sw).colour == BLUE
    img, mark = cell(
        1.0, BLUE, painted=GREEN
    )  # far from both, but no nearer another swatch: no fixed tolerance
    assert render_checked(img, mark, drawn(1.0, BLUE), [drawn(0.7, BLUE)]).colour == BLUE


def test_colour_snap_limit_from_page_swatches() -> None:
    sw = [drawn(0.7, "1168a2"), drawn(0.7, RED)]
    assert snap_colour(drawn(0.7, "1268a1"), sw).colour == "1168a2"
    near_ = [drawn(0.7, "1168a2"), drawn(0.7, "1468a2")]  # the page's own colours are 3 apart
    assert snap_colour(drawn(0.7, "1268a0"), near_).colour == "1268a0"  # 2.2 away: not within 1.5
    assert (
        snap_colour(drawn(0.7, "1268a1"), [drawn(0.7, "1168a2")]).colour == "1268a1"
    )  # one colour
    assert snap_colour(
        drawn(0.7, "1268a1"), [drawn(0.7, "1168a2"), drawn(0.2, "1168a2")]
    ).colour == ("1268a1")  # two swatches, one distinct colour: no snap


def test_single_swatch_colour_needs_band_setting() -> None:
    img, mark = cell(0.7)
    got = match_cell(img, mark, keys(drawn(0.7), drawn(0.3)), None, EDGE)
    assert (got.wording, got.reason) == (None, NO_BAND)
    got = match_cell(img, mark, keys(drawn(0.3)), BAND, EDGE)
    assert (got.wording, got.reason) == (None, OUTSIDE_BAND)


def test_glyph_cell_matches_drawn_swatch_only_when_all_swatch_colours_distinct() -> None:
    img, _ = cell(0.0)
    mark = Mark(BBox(10, 10, 20, 20), RED, 1, "●")
    distinct = keys(drawn(0.7, BLUE), drawn(0.7, RED))
    assert match_cell(img, mark, distinct, BAND, EDGE).wording == "Meaning two"
    shared = keys(drawn(0.7, BLUE), drawn(0.7, RED), drawn(0.2, RED))
    got = match_cell(img, mark, shared, BAND, EDGE)
    assert (got.wording, got.reason) == (None, COLOURS_SHARED)
    img, dmark = cell(1.0, GREEN)  # a drawn cell and a glyph key
    glyph_keys = keys(glyph_signature("■", GREEN), glyph_signature("■", RED))
    assert match_cell(img, dmark, glyph_keys, BAND, EDGE).wording == "Meaning one"
    uncoloured = keys(glyph_signature("■", GREEN), glyph_signature("*", None))
    assert match_cell(img, dmark, uncoloured, BAND, EDGE).reason == COLOURS_SHARED


def test_two_wordings_same_glyph_signature_match_nothing() -> None:
    sig = glyph_signature("■", RED)
    got = match_swatch([sig, sig], sig, owners=["Meaning one", "Meaning two"])
    assert (got.index, got.reason) == (None, "same_signature_two_wordings")
    assert (
        match_swatch([sig, sig], sig, owners=["Meaning one", "Meaning one"]).index == 0
    )  # a repeat
    assert match_swatch([sig, sig], sig).index is None  # owners unknown: cannot prove a repeat


def test_unmeasurable_grey_mark_is_unknown() -> None:
    page = keys(drawn(0.7), drawn(0.3))
    img, mark = cell(0.7, GREY)
    assert match_cell(img, mark, page, BAND, EDGE).reason == UNMEASURABLE
    img, mark = cell(0.0)  # a blue vector mark that renders no coloured pixel
    assert match_cell(img, mark, page, BAND, EDGE).reason == UNMEASURABLE
    assert match_cell(None, cell(0.7)[1], page, BAND, EDGE).reason == UNMEASURABLE  # no render


def test_a_match_near_the_band_edge_is_flagged_near_miss() -> None:
    page = keys(drawn(0.9))
    img, mark = cell(0.9)
    assert match_cell(img, mark, page, BAND, EDGE).near_miss is False
    img, mark = cell(0.74)  # 0.16 from the swatch: inside 0.17, within 0.02 of the edge
    got = match_cell(img, mark, page, BAND, EDGE)
    assert (got.wording, got.near_miss) == ("Meaning one", True)
    assert got.ink_distance is not None and abs(got.ink_distance - 0.16) < 1e-6


def test_every_reason_is_listed_in_the_module() -> None:
    assert {"ok", UNMEASURABLE, NO_BAND, OUTSIDE_BAND, COLOURS_SHARED} <= set(cm.REASONS)
    assert len(cm.REASONS) == len(set(cm.REASONS))
