"""A page's own key: each legend wording and the mark MEASURED beside it (ADR 0055, P4b B1).

Synthetic geometry and fictitious wordings ("Meaning one"); nothing here is a claim about a carrier.
"""

import inspect

from PIL import Image, ImageDraw

from core.chunking.page_key import (
    NO_MARK,
    REPEAT_DISAGREES,
    SAME_SIGNATURE,
    PageKeys,
    page_keys,
)
from core.chunking.render import PageImage
from core.models.blocks import Page, Shape, Word
from tests.unit.pdf_builders import square, word

BLUE, RED, GREEN = "0058a4", "d13239", "41ad49"


def _page(swatches: list[tuple[Shape, float]], words: list[Word]) -> tuple[Page, PageImage]:
    """Each swatch is drawn filling `ink` of its box's width, so its rendered ink share is known."""
    im = Image.new("RGB", (400, 200), "white")
    draw = ImageDraw.Draw(im)
    for s, ink in swatches:
        b = s.box
        draw.rectangle((b.x0, b.y0, b.x0 + round(b.w * ink) - 1, b.y1 - 1), fill="#" + str(s.fill))
    return Page(1, 400.0, 200.0, tuple(words), tuple(s for s, _ in swatches)), PageImage(im, 400.0)


def _strip(y: float, inks: list[float], colour: str = BLUE) -> tuple[list, list[Word]]:
    """One key line: a swatch, then its wording, for "Meaning one", "Meaning two", ..."""
    names = ["Meaning one", "Meaning two", "Meaning three"]
    shapes = [(square(25 + 120 * i, y + 5, colour), ink) for i, ink in enumerate(inks)]
    words = [word(names[i], 34 + 120 * i, y, 70.0) for i in range(len(inks))]
    return shapes, words


def _by_wording(got: PageKeys) -> dict[str, tuple[str | None, str | None, float | None]]:
    return {k.wording: (k.sig.glyph, k.sig.colour, k.sig.ink) for k in got.keys}


def test_two_wordings_same_glyph_signature_gives_no_key() -> None:
    words = [
        word("•", 20, 20, 5.0, colour=RED),
        word("Meaning one", 30, 20, 70.0),
        word("•", 20, 60, 5.0, colour=RED),
        word("Meaning two", 30, 60, 70.0),
        word("•", 20, 100, 5.0, colour=GREEN),
        word("Meaning three", 30, 100, 70.0),
    ]
    page, img = _page([], words)
    got = page_keys(page, img, ["Meaning one", "Meaning two", "Meaning three"])
    assert [k.wording for k in got.keys] == ["Meaning three"]
    assert got.refused == {"Meaning one": SAME_SIGNATURE, "Meaning two": SAME_SIGNATURE}


def test_repeated_key_merged_only_when_copies_agree() -> None:
    names = ["Meaning one", "Meaning two", "Meaning three"]
    s1, w1 = _strip(20, [1.0, 0.5, 0.2])
    s2, w2 = _strip(120, [1.0, 0.5, 0.2])  # the same key printed under a second table
    page, img = _page(s1 + s2, w1 + w2)
    got = page_keys(page, img, names)
    assert got.refused == {}
    assert {k.wording for k in got.keys} == set(names)
    assert all(k.how == "swatch_repeated" for k in got.keys)
    inks = {w: v[2] for w, v in _by_wording(got).items()}
    assert inks["Meaning one"] is not None and abs(inks["Meaning one"] - 1.0) < 0.05

    s3, w3 = _strip(120, [1.0, 0.5, 0.2], RED)  # the second copy in another colour
    page, img = _page(s1 + s3, w1 + w3)
    assert page_keys(page, img, names).refused == dict.fromkeys(names, REPEAT_DISAGREES)

    s4, w4 = _strip(
        120, [0.7, 0.5, 0.2]
    )  # 0.3 apart; inks of different wordings are at least 0.2 apart
    page, img = _page(s1 + s4, w1 + w4)
    got = page_keys(page, img, names)
    assert got.refused == {"Meaning one": REPEAT_DISAGREES}
    assert {k.wording for k in got.keys} == {"Meaning two", "Meaning three"}


def test_wording_matched_with_reader_normalisation() -> None:
    swatch = (square(25, 25, BLUE), 1.0)
    page, img = _page([swatch], [word("Low–Hazard  RISKS", 34, 20, 80.0)])  # an en dash
    got = page_keys(page, img, ["low-hazard risks"])
    assert [k.wording for k in got.keys] == ["low-hazard risks"] and got.refused == {}
    assert got.keys[0].sig.colour == BLUE and got.keys[0].how == "swatch"


def test_markless_wording_never_matches() -> None:
    shapes, words = _strip(20, [1.0])  # "Meaning one" has its swatch
    words.append(word("Meaning two", 200, 150, 70.0))  # printed with nothing beside it
    page, img = _page(shapes, words)
    got = page_keys(page, img, ["Meaning one", "Meaning two", "Meaning four"])
    assert [k.wording for k in got.keys] == ["Meaning one"]
    assert got.refused == {"Meaning two": NO_MARK, "Meaning four": NO_MARK}


def test_model_mark_hint_never_used() -> None:
    # page_keys has no parameter through which a model's mark description could reach it
    assert list(inspect.signature(page_keys).parameters) == ["page", "image", "wordings"]
    shapes, words = _strip(20, [1.0])
    words.append(word("●", 300, 150, 6.0, colour=BLUE))  # a glyph on the page, beside no wording
    page, img = _page(shapes, words)
    got = page_keys(page, img, ["Meaning one", "●", "filled dark blue circle"])
    assert _by_wording(got)["Meaning one"][0] is None  # the drawn swatch, not the glyph
    assert [k.wording for k in got.keys] == ["Meaning one"]
    assert set(got.refused) == {"●", "filled dark blue circle"}


def test_text_token_key_carries_its_colour() -> None:
    words = [
        word("•", 20, 20, 5.0, colour=GREEN),
        word("Meaning one", 30, 20, 70.0),
        word("•-", 20, 60, 8.0, colour=RED),
        word("Meaning two", 32, 60, 70.0),
        word("• Meaning three", 20, 100, 90.0, colour=BLUE),  # the token fused into its run
    ]
    page, img = _page([], words)
    got = page_keys(page, img, ["Meaning one", "Meaning two", "Meaning three"])
    assert got.refused == {}
    assert _by_wording(got) == {
        "Meaning one": ("•", GREEN, None),
        "Meaning two": ("•", RED, None),
        "Meaning three": ("•", BLUE, None),
    }
    assert {k.how for k in got.keys} == {"token"}
