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

The drawn key's completeness guard (B8): a measurable drawn swatch beside text in a drawn key's row
or column, on a page that prints that key, whose label is no keyed wording, means the legend reader
missed (or the code refused) a wording; `drawn_incomplete` says so and the caller makes drawn cells
unknown. A missed wording whose swatch is not measurable (grey, faded) is not caught.

Wordings are compared with the reader's normalisation (sections_rows.text_forms: NFKC, dashes,
case, punctuation, hyphens), the same one legend and section candidates are verified with.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations

from core.chunking.label_beside import label_after, plain_words
from core.chunking.marks import glyph_marks, group_marks, is_chromatic, is_symbol_char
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
# A1 (owner ruling 2026-12-14): a printed abbreviation of two to four capitals, "/" or "." allowed
# between them ("N/A", "N.R."), keys the wording after its ":" or "=". One letter stays the pattern
# path's ("Y=Yes"), as `_is_token` says.
_ABBR = r"[A-Z](?:[./]?[A-Z]){1,3}\.?"
_LETTERED = re.compile(rf"^({_ABBR})\s*[:=]\s*(.*)$")


@dataclass(frozen=True)
class Key:
    wording: str  # as the reader gave it
    sig: Signature
    how: str  # swatch | token, with "_repeated" when the page prints the key more than once


@dataclass(frozen=True)
class PageKeys:
    keys: tuple[Key, ...] = ()
    refused: Mapping[str, str] = field(default_factory=dict)  # wording -> reason
    drawn_incomplete: bool = False  # B8: a drawn key's rows/columns hold a swatch no key explains


@dataclass(frozen=True)
class _Anchor:
    forms: frozenset[str]  # the label's normalised forms
    sig: Signature | None
    how: str
    page: int
    box: BBox  # the mark (swatch, glyph or token word)


def _forms(text: str) -> frozenset[str]:
    return frozenset(f for f in text_forms(text) if f.strip())


def _is_token(ch: str) -> bool:
    """A key symbol: a square, check or font glyph, an asterisk, or a non-ASCII bullet ("•").
    A letter or digit is never a token (a "Y=Yes" key is the pattern path's)."""
    if is_symbol_char(ch) or ch == "*":
        return True
    return unicodedata.category(ch) == "Po" and not ch.isascii()


def _token(words: list[Word], w: Word, marked: set[BBox], page: int) -> _Anchor | None:
    """A word that is one token, labelled by the words right of it; or a run whose first character is
    a token and whose rest is the label. The token carries the run's colour."""
    text = w.text.strip()
    if not text or not _is_token(text[0]) or w.box in marked:
        return None
    sig = glyph_signature(text[0], w.colour)
    rest = text[1:].strip(_SEP + " ")
    if rest:
        return _Anchor(_forms(rest), sig, "token", page, w.box)
    lab = label_after(words, w.box)
    return _Anchor(_forms(lab[0]), sig, "token", page, w.box) if lab else None


def abbreviation(text: str) -> str | None:
    """The letters of a bare printed abbreviation ("N/A", "NA", "N.A." -> "NA"), else None (A1)."""
    t = text.strip()
    return re.sub(r"[./]", "", t) if re.fullmatch(_ABBR, t) else None


def _lettered(words: list[Word], w: Word, marked: set[BBox], page: int) -> _Anchor | None:
    """A1: an abbreviation and its separator, labelled by the rest of its run or the words right of
    it ("N/A: Not available"). Its glyph is the abbreviation's letters, so a cell printing "NA" or
    "N/A" is the same mark; it carries the run's colour."""
    m = _LETTERED.match(w.text.strip())
    if m is None or w.box in marked:
        return None
    sig = glyph_signature(abbreviation(m.group(1)) or m.group(1), w.colour)
    rest = m.group(2).strip()
    if rest:
        return _Anchor(_forms(rest), sig, "token", page, w.box)
    lab = label_after(words, w.box)
    return _Anchor(_forms(lab[0]), sig, "token", page, w.box) if lab else None


def _anchors(page: Page, image: PageImage | None) -> list[_Anchor]:
    words = plain_words(page)
    marks = group_marks(page) + glyph_marks(page)
    out = [
        _Anchor(_forms(lab[0]), mark_signature(image, m), "swatch", page.number, m.box)
        for m in marks
        if (lab := label_after(words, m.box))
    ]
    marked = {m.box for m in marks}
    n = page.number
    return out + [
        a for w in words if (a := _token(words, w, marked, n) or _lettered(words, w, marked, n))
    ]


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


def _aligned(a: BBox, b: BBox) -> bool:
    """In one row (the boxes overlap vertically) or one column (they overlap horizontally)."""
    return (a.y0 < b.y1 and b.y0 < a.y1) or (a.x0 < b.x1 and b.x0 < a.x1)


def _measurable_swatch(a: _Anchor) -> bool:
    s = a.sig
    return (
        a.how == "swatch"
        and s is not None
        and s.glyph is None
        and bool(s.ink)
        and is_chromatic(s.colour)
    )


def _drawn_incomplete(
    anchors: list[_Anchor], found: Mapping[str, list[_Anchor]], keys: Sequence[Key]
) -> bool:
    """B8: more distinct labels beside measurable drawn swatches in the drawn keys' rows and columns
    (on the pages printing them; the legend block as measured) than wordings with a drawn key. Each
    label that holds a keyed wording counts as that wording, so a key printed twice counts once."""
    drawn = [k for k in keys if k.sig.glyph is None]
    spots = [(a.page, a.box) for k in drawn for a in found[k.wording]]
    forms = [(k.wording, _forms(k.wording)) for k in drawn]
    near = [
        a for a in anchors
        if _measurable_swatch(a) and any(n == a.page and _aligned(a.box, b) for n, b in spots)
    ]  # fmt: skip
    seen = {next((wd for wd, f in forms if a.forms & f), a.forms) for a in near}
    return len(seen) > len(drawn)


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
    kept = _drop_shared(keys, refused)
    return PageKeys(tuple(kept), refused, _drawn_incomplete(anchors, found, kept))


def page_keys(page: Page, image: PageImage | None, wordings: Sequence[str]) -> PageKeys:
    """Each wording's key measured on this page, and the reason for every wording that has none."""
    return document_keys([(page, image)], wordings)
