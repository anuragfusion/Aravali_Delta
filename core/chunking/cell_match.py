"""A grid cell's mark matched to its page's own key (ADR 0055, P4b B2). The page reader's path only.

The cell's mark is MEASURED (glyph and colour from the text layer, ink and colour from the rendered
page) and matched to a Key measured beside a printed wording where the key is printed (B7, rule C:
the document's keys, page_key.document_keys). Every limit but one is read off those keys:
- a colour snaps to the nearest key colour within half the smallest gap between the page's distinct key
  colours (two vector shades of one printed colour);
- the rendered colour replaces the vector colour only when it is nearer ANOTHER key colour than the
  mark's own (an overlay on the page), never by a fixed tolerance;
- drawn marks of one colour are told apart by rendered ink: the nearest key, within
  Settings.swatch_ink_band (None = fail closed); inside the band but within
  Settings.swatch_ink_near_edge of its edge is a match flagged `near_miss`, for a signal to count;
- a glyph cell may take a drawn key (or a drawn cell a glyph key) only when every key colour on the
  page is distinct, so colour alone identifies the key (owner ruling 2);
- a drawn mark that is not chromatic, or has no rendered pixels, is unknown (owner ruling 3).
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import combinations

from core.chunking.marks import is_chromatic
from core.chunking.page_key import Key, PageKeys
from core.chunking.render import PageImage
from core.chunking.signature import (
    Signature,
    colour_distance,
    drawn_signature,
    glyph_signature,
    match_swatch,
)
from core.models.tables import Mark

OK = "ok"
NO_KEY = "no_key_on_page"
UNMEASURABLE = "unmeasurable_mark"  # not chromatic, no render, or no coloured pixel rendered
NO_SAME = "no_key_of_this_signature"
SAME_SIGNATURE = "same_signature_two_wordings"
COLOURS_SHARED = "cross_kind_colours_not_distinct"  # ruling 2: colour alone cannot name the key
NO_BAND = "no_band"
OUTSIDE_BAND = "ink_outside_band"
TIE = "ink_tie"
REASONS = (
    OK,
    NO_KEY,
    UNMEASURABLE,
    NO_SAME,
    SAME_SIGNATURE,
    COLOURS_SHARED,
    NO_BAND,
    OUTSIDE_BAND,
    TIE,
)


@dataclass(frozen=True)
class CellMatch:
    wording: str | None
    reason: str  # one of REASONS
    near_miss: bool = False
    measured: Signature | None = (
        None  # the signature that was matched (after snap and render check)
    )
    ink_distance: float | None = None  # to the nearest same-colour drawn key, when one was compared


def _colours(swatches: Sequence[Signature]) -> list[str]:
    return sorted({s.colour for s in swatches if s.colour})


def snap_colour(sig: Signature, swatches: Sequence[Signature]) -> Signature:
    """The nearest swatch colour, when the mark's colour is within half the smallest distance between
    the page's distinct swatch colours. Fewer than two distinct colours: unchanged (no limit to read)."""
    cols = _colours(swatches)
    if sig.colour is None or sig.colour in cols or len(cols) < 2:
        return sig
    limit = min(colour_distance(a, b) for a, b in combinations(cols, 2)) / 2
    best = min(cols, key=lambda c: colour_distance(c, sig.colour or ""))
    return replace(sig, colour=best) if colour_distance(best, sig.colour) < limit else sig


def render_checked(
    image: PageImage, mark: Mark, sig: Signature, swatches: Sequence[Signature]
) -> Signature:
    """The rendered colour, as the nearest OTHER swatch colour, only when it is nearer that one than
    the mark's own colour. Nothing coloured rendered: colour None (unmeasurable)."""
    seen = image.colour_at(mark.box)
    if seen is None:
        return replace(sig, colour=None)
    if sig.colour is None:
        return sig
    own = colour_distance(seen, sig.colour)
    others = [(colour_distance(seen, c), c) for c in _colours(swatches) if c != sig.colour]
    best = min(others, default=None)
    return replace(sig, colour=best[1]) if best is not None and best[0] < own else sig


def measure(image: PageImage | None, mark: Mark, swatches: list[Signature]) -> Signature | None:
    """The mark's signature: glyph and colour, or drawn colour and rendered ink. None: unmeasurable."""
    if mark.symbol:
        return snap_colour(glyph_signature(mark.symbol, mark.colour or None), swatches)
    if image is None or not is_chromatic(mark.colour):
        return None
    sig = drawn_signature(image, mark.box, mark.colour)
    if sig.ink is None:
        return None
    sig = render_checked(image, mark, snap_colour(sig, swatches), swatches)
    return sig if sig.colour is not None else None


def _by_colour(sig: Signature, keys: Sequence[Key]) -> CellMatch:
    """A cell matched to a key of the OTHER representation (glyph vs drawn), by colour alone."""
    hits = [k for k in keys if (k.sig.glyph is None) != (sig.glyph is None) and k.sig.colour]
    hits = [k for k in hits if k.sig.colour == sig.colour]
    if not hits:
        return CellMatch(None, NO_SAME)
    cols = [k.sig.colour for k in keys]
    if None in cols or len(set(cols)) != len(cols):
        return CellMatch(None, COLOURS_SHARED)
    return CellMatch(hits[0].wording, OK)


def _glyph(sig: Signature, keys: Sequence[Key]) -> CellMatch:
    got = match_swatch([k.sig for k in keys], sig, owners=[k.wording for k in keys])
    if got.index is not None:
        return CellMatch(keys[got.index].wording, OK)
    if got.reason == SAME_SIGNATURE:
        return CellMatch(None, SAME_SIGNATURE)
    return _by_colour(sig, keys)


def _drawn(sig: Signature, keys: Sequence[Key], band: float | None, near_edge: float) -> CellMatch:
    ink = sig.ink or 0.0  # measure never returns a drawn signature without ink
    same = sorted(
        (abs(k.sig.ink - ink), k.wording)
        for k in keys
        if k.sig.glyph is None and k.sig.colour == sig.colour and k.sig.ink is not None
    )
    if not same:
        return _by_colour(sig, keys)
    if band is None:
        return CellMatch(None, NO_BAND)
    dist, wording = same[0]
    if dist > band:
        return CellMatch(None, OUTSIDE_BAND, ink_distance=dist)
    if len(same) > 1 and same[1][0] == dist:
        return CellMatch(None, TIE, ink_distance=dist)
    return CellMatch(wording, OK, band - dist <= near_edge, ink_distance=dist)


def match_cell(
    image: PageImage | None, mark: Mark, keys: PageKeys, band: float | None, near_edge: float
) -> CellMatch:
    """The key wording a cell's mark matches on its own page, or None with the reason."""
    if not keys.keys:
        return CellMatch(None, NO_KEY)
    sig = measure(image, mark, [k.sig for k in keys.keys])
    if sig is None:
        return CellMatch(None, UNMEASURABLE)
    got = (
        _glyph(sig, keys.keys) if sig.glyph is not None else _drawn(sig, keys.keys, band, near_edge)
    )
    return replace(got, measured=sig)
