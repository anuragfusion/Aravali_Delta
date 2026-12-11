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

from core.chunking.legend import label_after
from core.chunking.marks import glyph_marks, group_marks
from core.chunking.render import CHROMA, PageImage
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
    """Ink = the share of pixels in `box` that are coloured (PageImage's own CHROMA test).
    None when the box covers no pixels."""
    px = image._pixels(box)  # noqa: SLF001  the render module owns pixel reading
    ink = sum(1 for p in px if max(p) - min(p) >= CHROMA) / len(px) if px else None
    return Signature(None, colour.lower(), ink)


def nearest_swatch(swatches: Sequence[Signature], mark: Signature) -> int | None:
    """Index of the page swatch the mark matches, or None.

    A glyph mark matches a swatch with the same token and colour (the first, if the key repeats it).
    A drawn mark matches only drawn swatches of its own colour, by smallest ink difference, and only if
    that is strictly nearest and within half the smallest gap between that colour's distinct swatch
    ink values. With ONE same-colour swatch there is no gap to measure: it is accepted on colour alone,
    ink does not disambiguate (a lone swatch has nothing to be confused with)."""
    if mark.glyph is not None:
        return next(
            (i for i, s in enumerate(swatches) if (s.glyph, s.colour) == (mark.glyph, mark.colour)),
            None,
        )
    if mark.ink is None:
        return None
    cands = [
        (i, s.ink)
        for i, s in enumerate(swatches)
        if s.glyph is None and s.colour == mark.colour and s.ink is not None
    ]
    if len(cands) <= 1:
        return cands[0][0] if cands else None
    inks = sorted({ink for _, ink in cands})
    if len(inks) < 2:
        return None  # same-coloured swatches that cannot be told apart
    limit = min(b - a for a, b in zip(inks, inks[1:], strict=False)) / 2
    dist = sorted((abs(ink - mark.ink), i) for i, ink in cands)
    if dist[0][0] > limit or dist[0][0] == dist[1][0]:
        return None
    return dist[0][1]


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

    1. Label-adjacent: exactly one swatch or glyph whose label (legend.label_after) is the wording.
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
