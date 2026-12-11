"""The document profile (ADR 0050): the body style and the gap between body lines, measured from the
document itself instead of assumed in points. Pure and deterministic: the same bytes give the same
profile. Measured and reported only; no chunker rule reads it yet (parser plan PR 4; F3 is next).
Imports nothing from core.chunking.
"""

import math
import re
import statistics
from collections import Counter
from collections.abc import Sequence

from core.models.blocks import Page, ParsedDocument, Word
from core.models.profile import DocumentProfile, Style

# These shape the profile, not the chunks. When a chunker rule reads the profile they join the
# layout parameters pinned to the chunker version (ADR 0051).
# Words whose centres sit within this share of the page's median height share a line.
_LINE_TOL = 0.5
_BREAK = 2.0  # a gap over this many body heights is a paragraph or section break, not line spacing
_TOP = 8  # styles listed in the profile
_SUFFIX = re.compile(r"[-,]")


def font_family(name: str | None) -> str | None:
    """'JJIIXP+Lato-Bold' -> 'lato': the subset prefix and the weight or style suffix dropped."""
    if not name:
        return None
    family = _SUFFIX.split(name.split("+", 1)[-1], maxsplit=1)[0].strip().lower()
    return family or None


def style_of(w: Word) -> Style:
    return Style(math.floor(w.box.h + 0.5), w.bold, font_family(w.font), w.colour)


def _text_words(page: Page) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0 and w.text.strip()]


def _lines(words: Sequence[Word]) -> list[list[Word]]:
    """Words grouped into lines with a tolerance from the page's own word heights, not in points."""
    if not words:
        return []
    tol = _LINE_TOL * statistics.median(w.box.h for w in words)
    out: list[list[Word]] = []
    for w in sorted(words, key=lambda w: (w.box.cy, w.box.x0)):
        if out and abs(out[-1][0].box.cy - w.box.cy) <= tol:
            out[-1].append(w)
        else:
            out.append([w])
    return out


def _ranked(chars: Counter[Style]) -> list[tuple[Style, int]]:
    """Most characters first. A tie goes to the smaller, plainer style, so the order never depends
    on the order the parser returned the words in."""
    return sorted(
        chars.items(),
        key=lambda kv: (-kv[1], kv[0].height, kv[0].bold, kv[0].font or "", kv[0].colour or ""),
    )


def _census(words: Sequence[Word]) -> Counter[Style]:
    chars: Counter[Style] = Counter()
    for w in words:
        chars[style_of(w)] += len(w.text.strip())
    return chars


def _body_gap(doc: ParsedDocument, body: Style) -> float | None:
    """The median gap between two consecutive lines both set mostly in the body style."""
    gaps: list[float] = []
    for page in doc.pages:
        lines = _lines(_text_words(page))
        styles = [_ranked(_census(ln))[0][0] for ln in lines]
        for i in range(1, len(lines)):
            if styles[i - 1] == body and styles[i] == body:
                gap = min(w.box.y0 for w in lines[i]) - max(w.box.y1 for w in lines[i - 1])
                if 0 <= gap <= _BREAK * body.height:
                    gaps.append(gap)
    return round(statistics.median(gaps), 2) if gaps else None


def measure(doc: ParsedDocument) -> DocumentProfile:
    chars = _census([w for page in doc.pages for w in _text_words(page)])
    if not chars:
        return DocumentProfile(None, 0.0, None, ())
    ranked = _ranked(chars)
    body, n = ranked[0]
    share = round(n / sum(chars.values()), 3)
    return DocumentProfile(body, share, _body_gap(doc, body), tuple(ranked[:_TOP]))
