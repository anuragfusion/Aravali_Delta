"""A page's own key: each legend wording with the mark MEASURED beside it on the text layer (ADR 0055).

document_keys (B7, rule C) gathers the same measurement over every page that prints the key.

The legend reader gives wordings; code finds, on the same page, the drawn swatch, coloured glyph or
text token printed immediately left of each wording, and measures its Signature. The reader's `mark`
string ("●", "filled dark blue circle") is never an input here: page_keys takes wordings only.

Fail closed, with a reason per wording:
- no mark beside the wording: no key (a wording without a mark never borrows one);
- a key printed twice on the page (two stacked tables): one key only if the copies agree, i.e. the same
  glyph and colour and, for drawn swatches, inks no farther apart than half the smallest ink gap
  between swatches of different wordings on that page (a threshold read off the page, not a constant);
- two different wordings with the same signature: neither gets a key.

Wordings are compared with the reader's normalisation (sections_rows.text_forms: NFKC, dashes,
case, punctuation, hyphens), the same one legend and section candidates are verified with.
"""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations

from core.chunking.label_beside import label_after, plain_words
from core.chunking.marks import glyph_marks, group_marks, is_symbol_char
from core.chunking.render import PageImage
from core.chunking.signature import Signature, glyph_signature, mark_signature
from core.enrichment.sections_rows import text_forms
from core.models.blocks import BBox, Page, Word

NO_MARK = "no_mark_beside_wording"
NO_WORDS = "wording_has_no_words"
UNMEASURED = "mark_not_measured"  # a drawn swatch with no rendered page to measure it on
REPEAT_DISAGREES = "repeated_key_disagrees"
SAME_SIGNATURE = "same_signature_two_wordings"
REASONS = (NO_MARK, NO_WORDS, UNMEASURED, REPEAT_DISAGREES, SAME_SIGNATURE)
_SEP = "-–—=:"  # printed between a token and its wording ("✓- Appetite", "• Target classes")


@dataclass(frozen=True)
class Key:
    wording: str  # as the reader gave it
    sig: Signature
    how: str  # swatch | token, with "_repeated" when the page prints the key more than once


@dataclass(frozen=True)
class PageKeys:
    keys: tuple[Key, ...] = ()
    refused: Mapping[str, str] = field(default_factory=dict)  # wording -> reason


@dataclass(frozen=True)
class _Anchor:
    forms: frozenset[str]  # the label's normalised forms
    sig: Signature | None
    how: str


def _forms(text: str) -> frozenset[str]:
    return frozenset(f for f in text_forms(text) if f.strip())


def _is_token(ch: str) -> bool:
    """A key symbol: a square, check or font glyph, an asterisk, or a non-ASCII bullet ("•").
    A letter or digit is never a token (a "Y=Yes" key is the pattern path's)."""
    if is_symbol_char(ch) or ch == "*":
        return True
    return unicodedata.category(ch) == "Po" and not ch.isascii()


def _token(words: list[Word], w: Word, marked: set[BBox]) -> _Anchor | None:
    """A word that is one token, labelled by the words right of it; or a run whose first character is
    a token and whose rest is the label. The token carries the run's colour."""
    text = w.text.strip()
    if not text or not _is_token(text[0]) or w.box in marked:
        return None
    sig = glyph_signature(text[0], w.colour)
    rest = text[1:].strip(_SEP + " ")
    if rest:
        return _Anchor(_forms(rest), sig, "token")
    lab = label_after(words, w.box)
    return _Anchor(_forms(lab[0]), sig, "token") if lab else None


def _anchors(page: Page, image: PageImage | None) -> list[_Anchor]:
    words = plain_words(page)
    marks = group_marks(page) + glyph_marks(page)
    out = [
        _Anchor(_forms(lab[0]), mark_signature(image, m), "swatch")
        for m in marks
        if (lab := label_after(words, m.box))
    ]
    marked = {m.box for m in marks}
    return out + [a for w in words if (a := _token(words, w, marked))]


def _ink_gap(found: Mapping[str, list[_Anchor]]) -> float | None:
    """The smallest ink difference between swatches beside DIFFERENT wordings on this page."""
    inks = [[a.sig.ink for a in v if a.sig and a.sig.ink is not None] for v in found.values()]
    gaps = [abs(x - y) for a, b in combinations(inks, 2) for x in a for y in b]
    return min(gaps) if gaps else None


def _merge(copies: list[_Anchor], gap: float | None) -> Signature | None:
    """One signature for a key printed more than once, or None when the copies disagree."""
    sigs = [a.sig for a in copies if a.sig is not None]
    if len({(s.glyph, s.colour) for s in sigs}) != 1:
        return None
    inks = [s.ink for s in sigs if s.ink is not None]
    if not inks:
        return sigs[0]
    spread = max(inks) - min(inks)
    if spread > 0 and (gap is None or spread > gap / 2):
        return None
    return Signature(sigs[0].glyph, sigs[0].colour, sum(inks) / len(inks))


def _key(wording: str, copies: list[_Anchor], gap: float | None) -> Key | str:
    """The wording's key, or the reason it has none."""
    if not copies:
        return NO_MARK
    if any(a.sig is None for a in copies):
        return UNMEASURED
    sig = _merge(copies, gap)
    if sig is None:
        return REPEAT_DISAGREES
    return Key(wording, sig, copies[0].how + ("_repeated" if len(copies) > 1 else ""))


def _drop_shared(keys: list[Key], refused: dict[str, str]) -> list[Key]:
    """Two different wordings (after normalisation) with one signature: neither keeps a key."""
    owners: dict[Signature, set[frozenset[str]]] = {}
    for k in keys:
        owners.setdefault(k.sig, set()).add(_forms(k.wording))
    kept = []
    for k in keys:
        if len(owners[k.sig]) > 1:
            refused[k.wording] = SAME_SIGNATURE
        else:
            kept.append(k)
    return kept


def document_keys(
    pages: Sequence[tuple[Page, PageImage | None]], wordings: Sequence[str]
) -> PageKeys:
    """Rule C, one legend per document (ADR 0055 B7): each wording's key measured wherever the key is
    printed, each mark on its OWN page's render. Copies on different pages are one key only by the
    rule for a key printed twice on a page; otherwise refused, as on one page."""
    anchors = [a for page, image in pages for a in _anchors(page, image)]
    refused: dict[str, str] = {}
    found: dict[str, list[_Anchor]] = {}
    for wd in dict.fromkeys(wordings):
        want = _forms(wd)
        if not want:
            refused[wd] = NO_WORDS
        else:
            found[wd] = [a for a in anchors if a.forms & want]
    gap = _ink_gap(found)
    keys: list[Key] = []
    for wd, copies in found.items():
        got = _key(wd, copies, gap)
        if isinstance(got, Key):
            keys.append(got)
        else:
            refused[wd] = got
    return PageKeys(tuple(_drop_shared(keys, refused)), refused)


def page_keys(page: Page, image: PageImage | None, wordings: Sequence[str]) -> PageKeys:
    """Each wording's key measured on this page, and the reason for every wording that has none."""
    return document_keys([(page, image)], wordings)
