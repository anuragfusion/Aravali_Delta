"""A mark's SIGNATURE: what is measured, never what a model says it looks like.

A text glyph ("Y", "*", a font glyph, a coloured "■") is its NFKC token plus its colour when it has
one. A drawn mark (a vector shape) is its colour plus the share of coloured pixels inside its box on the
RENDERED page: a filled, a half-filled and an empty circle are one blue Shape in the vector data and
differ only in ink. A cell mark takes the meaning of the nearest swatch of the SAME page's own key; every
threshold is read off that key, so no numeric constant decides a match (a failure to match is fail
closed: None, and the entry stays for review).

Not covered: a key whose label sits left of or above its swatch, several lines of swatches, a swatch
drawn as an image, and a key on another page (the caller supplies the page's own swatches only).
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from core.chunking.label_beside import label_after
from core.chunking.marks import glyph_marks, group_marks
from core.chunking.render import PageImage
from core.models.blocks import BBox, Page, Word
from core.models.tables import Mark


@dataclass(frozen=True)
class Signature:
    glyph: str | None  # NFKC token of a text mark; None for a drawn mark
    colour: str | None  # 'rrggbb' lower-case, or None (an uncoloured glyph)
    ink: float | None  # rendered coverage 0..1 of a drawn mark; None for a glyph


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def glyph_signature(token: str, colour: str | None) -> Signature:
    return Signature(unicodedata.normalize("NFKC", token).strip(), colour and colour.lower(), None)


def drawn_signature(image: PageImage, box: BBox, colour: str) -> Signature:
    """Ink = the share of pixels in `box` that are coloured. None when the box covers no pixels."""
    return Signature(None, colour.lower(), image.ink_share(box))


@dataclass(frozen=True)
class SwatchMatch:
    index: int | None
    # ok | no_same_colour | same_signature_two_wordings | tie | far | ink_outside_band | no_band | no_ink
    reason: str
    near_miss: float | None = (
        None  # colour distance to the nearest swatch when none matched by colour
    )


def colour_distance(a: str, b: str) -> float:
    """Euclidean RGB distance between two 'rrggbb' colours. Counted only, never used to match."""
    ca, cb = (tuple(int(c[i : i + 2], 16) for i in (0, 2, 4)) for c in (a, b))
    return float(sum((x - y) ** 2 for x, y in zip(ca, cb, strict=True)) ** 0.5)


def _near_miss(swatches: Sequence[Signature], mark: Signature) -> float | None:
    if mark.colour is None:
        return None
    dists = [
        colour_distance(mark.colour, s.colour)
        for s in swatches
        if s.colour is not None and (s.glyph is None) == (mark.glyph is None)
    ]
    return min(dists) if dists else None


def _match_glyph(
    swatches: Sequence[Signature], mark: Signature, owners: Sequence[str] | None
) -> SwatchMatch:
    hits = [i for i, s in enumerate(swatches) if (s.glyph, s.colour) == (mark.glyph, mark.colour)]
    who: Sequence[object] = owners if owners is not None else range(len(swatches))
    if len({who[i] for i in hits}) > 1:
        return SwatchMatch(None, "same_signature_two_wordings")
    if hits:
        return SwatchMatch(hits[0], "ok")
    return SwatchMatch(None, "no_same_colour", _near_miss(swatches, mark))


def match_swatch(
    swatches: Sequence[Signature],
    mark: Signature,
    band: float | None = None,
    owners: Sequence[str] | None = None,
) -> SwatchMatch:
    """Which page swatch the mark matches, and why not when none.

    A glyph mark matches a swatch with the same token and colour. Two such swatches match only when
    `owners` (each swatch's wording) says they are one key printed twice; two different wordings, or
    owners not given, is no match (`same_signature_two_wordings`): the first would be a guess.
    A drawn mark matches only drawn swatches of its own colour (exact string; a close colour is counted
    in `near_miss`, never matched), by smallest ink difference, strictly nearest and within half the
    smallest gap between that colour's distinct swatch inks. With ONE same-colour swatch there is no gap
    to measure, so `band` (Settings.swatch_ink_band) is the guard: ink farther than that from the swatch
    is unknown, and band None is fail closed."""
    if mark.glyph is not None:
        return _match_glyph(swatches, mark, owners)
    if mark.ink is None:
        return SwatchMatch(None, "no_ink")
    cands = [
        (i, s.ink)
        for i, s in enumerate(swatches)
        if s.glyph is None and s.colour == mark.colour and s.ink is not None
    ]
    if not cands:
        return SwatchMatch(None, "no_same_colour", _near_miss(swatches, mark))
    if len(cands) == 1:
        if band is None:
            return SwatchMatch(None, "no_band")
        far = abs(cands[0][1] - mark.ink) > band
        return SwatchMatch(None, "ink_outside_band") if far else SwatchMatch(cands[0][0], "ok")
    inks = sorted({ink for _, ink in cands})
    if len(inks) < 2:
        return SwatchMatch(None, "tie")  # same-coloured swatches that cannot be told apart
    limit = min(b - a for a, b in zip(inks, inks[1:], strict=False)) / 2
    dist = sorted((abs(ink - mark.ink), i) for i, ink in cands)
    if dist[0][0] > limit:
        return SwatchMatch(None, "far")
    if dist[0][0] == dist[1][0]:
        return SwatchMatch(None, "tie")
    return SwatchMatch(dist[0][1], "ok")


def nearest_swatch(
    swatches: Sequence[Signature], mark: Signature, band: float | None = None
) -> int | None:
    return match_swatch(swatches, mark, band).index


def mark_signature(image: PageImage | None, mark: Mark) -> Signature | None:
    if mark.symbol:
        return glyph_signature(mark.symbol, mark.colour or None)
    if image is None:
        return None
    return drawn_signature(image, mark.box, mark.colour)


def entry_swatch(
    page: Page, image: PageImage | None, wording: str, line_wordings: Sequence[str] = ()
) -> Signature | None:
    """The swatch MEASURED beside an entry's wording on its page, or None.

    1. Label-adjacent: exactly one swatch or glyph whose label (label_beside.label_after) is the wording.
    2. Same-line key: `line_wordings` are the wordings of every entry printed on that line; the
    swatches on the line are paired k-th to k-th by x, ONLY when the counts are equal.
    Anything else (no swatch, two candidates) is None."""
    marks = group_marks(page) + glyph_marks(page)
    words = [w for w in page.words if w.rotation == 0.0]
    want = _norm(wording)
    hits = [m for m in marks if (lab := label_after(words, m.box)) and _norm(lab[0]) == want]
    if len(hits) == 1:
        return mark_signature(image, hits[0])
    if hits:
        return None
    return _same_line(image, marks, words, want, [_norm(w) for w in line_wordings])


def _same_line(
    image: PageImage | None, marks: list[Mark], words: list[Word], want: str, names: list[str]
) -> Signature | None:
    found = sorted((w for w in words if _norm(w.text) in names), key=lambda w: w.box.x0)
    texts = [_norm(w.text) for w in found]
    if want not in names or sorted(texts) != sorted(names) or len(set(names)) != len(names):
        return None  # a wording missing, or printed twice: the order cannot be trusted
    cy = sum(w.box.cy for w in found) / len(found)
    line = sorted(
        (m for m in marks if abs(m.box.cy - cy) <= max(m.box.h, 8.0)), key=lambda m: m.box.x0
    )
    if len(line) != len(found):
        return None
    return mark_signature(image, line[texts.index(want)])
