"""Is a printed status in the class's own row? (owner plan 2026-12-11, Step 2). Pure, no IO.

The label's words are found on the page (a label may wrap over lines); the band is every word whose
vertical centre is within `tol` of a label word's centre; the status must be whole tokens in that band,
OUTSIDE the label's own words. A symbol status (no a-z0-9 in it) is compared as the raw NFKC token,
never through `vision.norm`, which would turn it into nothing. No match, or no label: False.
"""

import re
import unicodedata

from core.chunking.vision import norm
from core.config.settings import WrapGeometry
from core.enrichment.label_wrap import wrapped_occurrences
from core.models.blocks import Page

_ALNUM = re.compile(r"[a-z0-9]")
_NEVER = "\x00"  # stands for a token that may not match (the label's own words)


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def is_symbol(status: str) -> bool:
    return not _ALNUM.search(nfkc(status).lower())


def has_tokens(hay: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return n > 0 and any(hay[i : i + n] == needle for i in range(len(hay) - n + 1))


def _parts(token: str, symbol: bool) -> list[str]:
    return [nfkc(token)] if symbol else norm(token).split()


def _label_idx(tokens: list[tuple[str, float]], label: str) -> list[set[int]]:
    """Every place the label's normalised words run, as the token indices they cover."""
    want = norm(label).split()
    flat = [(p, i) for i, (t, _) in enumerate(tokens) for p in _parts(t, False)]
    found = []
    for s in range(len(flat) - len(want) + 1):
        if want and [p for p, _ in flat[s : s + len(want)]] == want:
            found.append({i for _, i in flat[s : s + len(want)]})
    return found


def status_in_row(page: Page, label: str, status: str, tol: float) -> bool:
    tokens = [(t, wd.box.cy) for wd in page.words for t in wd.text.split()]
    symbol = is_symbol(status)
    need = nfkc(status).split() if symbol else norm(status).split()
    for own in _label_idx(tokens, label):
        ys = [tokens[i][1] for i in own]
        band = [
            (_parts(t, symbol) if i not in own else [_NEVER])
            for i, (t, y) in enumerate(tokens)
            if any(abs(y - ly) <= tol for ly in ys)
        ]
        if has_tokens([p for parts in band for p in parts], need):
            return True
    return False


def _spans(
    tokens: list[tuple[str, float]], page: Page, text: str, wrap: WrapGeometry | None
) -> list[tuple[float, float]]:
    """(top y, bottom y) of every printed occurrence: contiguous ones, plus wrapped ones when asked."""
    out = []
    for own in _label_idx(tokens, text):
        ys = [tokens[i][1] for i in own]
        out.append((min(ys), max(ys)))
    if wrap is not None:
        for boxes in wrapped_occurrences(page, text, wrap):
            ys = [b.cy for b in boxes]
            out.append((min(ys), max(ys)))
    return out


def heading_above(
    page: Page, heading: str, labels: list[str], wrap: WrapGeometry | None = None
) -> bool:
    """Some printed occurrence of the heading sits above EVERY label (y grows downward on the page).

    The heading's y is its lowest word and a label's y its highest, so a wrapped heading must clear
    the label whole. No labels, no printed heading, or a label not printed: False (not proven).
    With `wrap`, an occurrence may also be a label wrapped over one column (label_wrap).
    """
    tokens = [(t, wd.box.cy) for wd in page.words for t in wd.text.split()]
    if not labels:
        return False
    tops = []
    for label in labels:
        found = [top for top, _ in _spans(tokens, page, label, wrap)]
        if not found:
            return False
        tops.append(max(found))  # the lowest occurrence is the easiest to be above
    return any(bottom < min(tops) for _, bottom in _spans(tokens, page, heading, wrap))
