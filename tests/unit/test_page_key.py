"""A page's own key: each legend wording and the mark MEASURED beside it (ADR 0055, P4b B1).

Synthetic geometry and fictitious wordings ("Meaning one"); nothing here is a claim about a carrier.
"""

import inspect
from dataclasses import replace

from PIL import Image, ImageDraw

from core.chunking.page_key import (
    NO_MARK,
    REPEAT_DISAGREES,
    SAME_SIGNATURE,
    UNMEASURED,
    PageKeys,
    document_keys,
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


def _tokens(colours: tuple[str, str], number: int = 1) -> Page:
    """A key of two coloured bullets for "Meaning one" and "Meaning two"."""
    words = [
        word("•", 20, 20, 5.0, colour=colours[0]), word("Meaning one", 30, 20, 70.0),
        word("•", 20, 60, 5.0, colour=colours[1]), word("Meaning two", 30, 60, 70.0),
    ]  # fmt: skip
    return Page(number, 400.0, 200.0, tuple(words), ())


def test_document_keys_one_legend_for_the_document() -> None:
    """Rule C (ADR 0055 B7): the key measured where it is printed is the key of every page; a page
    that prints none borrows nothing of its own and changes nothing."""
    bare = Page(2, 400.0, 200.0, (word("Row one", 40, 100, 50.0),), ())
    names = ["Meaning one", "Meaning two"]
    got = document_keys([(_tokens((RED, GREEN)), None), (bare, None)], names)
    assert got.refused == {}
    assert _by_wording(got) == {"Meaning one": ("•", RED, None), "Meaning two": ("•", GREEN, None)}
    assert got == page_keys(_tokens((RED, GREEN)), None, names)  # one page: the page's key


def test_document_keys_two_different_legends_are_a_conflict() -> None:
    """The same wording beside a different mark on another page: no key for it (repeated key
    disagrees), and two wordings with one signature across pages: neither gets a key."""
    names = ["Meaning one", "Meaning two"]
    swapped = document_keys(
        [(_tokens((RED, GREEN)), None), (_tokens((GREEN, RED), 2), None)], names
    )
    assert swapped.keys == () and swapped.refused == dict.fromkeys(names, REPEAT_DISAGREES)
    one = Page(1, 400.0, 200.0, _tokens((RED, GREEN)).words[:2], ())
    two = Page(2, 400.0, 200.0, _tokens((GREEN, RED)).words[2:], ())  # "Meaning two" in red
    shared = document_keys([(one, None), (two, None)], names)
    assert shared.keys == () and shared.refused == dict.fromkeys(names, SAME_SIGNATURE)


def test_document_keys_drawn_swatch_measured_on_its_own_page() -> None:
    """A drawn key's ink is measured on the render of the page that prints it; an unrendered key
    page leaves the wording unmeasured (fail closed), never measured on another page's render."""
    shapes, words = _strip(20, [1.0, 0.5])
    keyed, img = _page(shapes, words)
    bare, bare_img = _page([], [word("Row one", 40, 100, 50.0)])
    names = ["Meaning one", "Meaning two"]
    got = document_keys([(keyed, img), (replace(bare, number=2), bare_img)], names)
    assert got == page_keys(keyed, img, names) and got.refused == {}
    assert document_keys([(keyed, None), (bare, bare_img)], names).refused == dict.fromkeys(
        names, UNMEASURED
    )


def test_drawn_key_looks_incomplete_when_a_key_row_swatch_has_another_label() -> None:
    """Guard (ADR 0055 B8): a measurable drawn swatch beside text in a drawn key's row, whose label is
    no keyed wording, means the reader missed a wording; all wordings given: no flag."""
    names = ["Meaning one", "Meaning two", "Meaning three"]
    shapes, words = _strip(20, [1.0, 0.5, 0.2])
    page, img = _page(shapes, words)
    assert page_keys(page, img, names).drawn_incomplete is False
    assert page_keys(page, img, names[:2]).drawn_incomplete is True  # "Meaning three" missed
    assert page_keys(page, img, names[1:]).drawn_incomplete is True  # the first one missed


def test_drawn_key_looks_incomplete_in_a_key_column() -> None:
    """A key printed as a column (one swatch per line): a missed wording below is in its column."""
    shapes = [(square(25, 25 + 30 * i, BLUE), ink) for i, ink in enumerate([1.0, 0.5, 0.2])]
    words = [word(n, 34, 20 + 30 * i, 70.0) for i, n in enumerate(["Meaning one", "Meaning two",
                                                                   "Meaning three"])]  # fmt: skip
    page, img = _page(shapes, words)
    assert page_keys(page, img, ["Meaning one", "Meaning two"]).drawn_incomplete is True


def test_a_swatch_off_the_key_rows_and_columns_is_not_the_key() -> None:
    """A labelled swatch elsewhere on the page (in no key row or column) does not flag; nor does a
    page with no image (nothing measured), nor a token-only key."""
    shapes, words = _strip(20, [1.0, 0.5])
    shapes.append((square(300, 155, BLUE), 0.3))
    words.append(word("Something else", 309, 150, 70.0))
    page, img = _page(shapes, words)
    names = ["Meaning one", "Meaning two"]
    assert page_keys(page, img, names).drawn_incomplete is False
    s3, w3 = _strip(20, [1.0, 0.5, 0.2])
    assert page_keys(_page(s3, w3)[0], None, names).drawn_incomplete is False
    assert page_keys(_tokens((RED, GREEN)), None, ["Meaning one"]).drawn_incomplete is False


def test_known_limit_a_missed_wording_with_a_grey_swatch_is_not_caught() -> None:
    """ADR 0055 B8 limit: a swatch that is not measurable (not chromatic) cannot be counted."""
    shapes, words = _strip(20, [1.0, 0.5])
    shapes.append((square(265, 25, "808080"), 0.6))
    words.append(word("Meaning three", 274, 20, 70.0))
    page, img = _page(shapes, words)
    assert page_keys(page, img, ["Meaning one", "Meaning two"]).drawn_incomplete is False


def test_a_refused_drawn_wording_leaves_the_key_incomplete() -> None:
    """A wording the reader gave whose drawn key is refused has no key: its swatch flags too."""
    names = ["Meaning one", "Meaning two", "Meaning three"]
    s1, w1 = _strip(20, [1.0, 0.5, 0.2])
    s2, w2 = _strip(120, [0.7, 0.5, 0.2])  # "Meaning one" printed twice, the copies disagree
    page, img = _page(s1 + s2, w1 + w2)
    got = page_keys(page, img, names)
    assert got.refused == {"Meaning one": REPEAT_DISAGREES} and got.drawn_incomplete is True


def test_a_printed_abbreviation_keys_the_wording_after_it_but_a_single_letter_never_does() -> None:
    """Owner ruling 2026-12-14 (ADR 0055 addendum A1): two to four capitals, with "/" or "." between
    them allowed, then ":" or "=", key the wording printed after them, fused in one run ("N/A: Meaning
    two") or as the next words ("N.R.:" then "Meaning three"). The glyph is the letters alone ("NA").
    One letter, or a digit, stays the pattern path's ("Y= Meaning one")."""
    words = [
        word("N/A: Meaning two", 20, 20, 120.0, colour="000000"),
        word("Y= Meaning one", 20, 60, 120.0),
        word("N.R.:", 20, 100, 20.0, colour="000000"), word("Meaning three", 44, 100, 70.0),
    ]  # fmt: skip
    page, img = _page([], words)
    got = page_keys(page, img, ["Meaning one", "Meaning two", "Meaning three"])
    assert got.refused == {"Meaning one": NO_MARK}
    assert _by_wording(got) == {
        "Meaning two": ("NA", "000000", None),
        "Meaning three": ("NR", "000000", None),
    }
    assert {k.how for k in got.keys} == {"token"}
