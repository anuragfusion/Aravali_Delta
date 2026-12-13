"""The label printed to the right of a swatch or glyph, read off the text layer.

Moved unchanged out of legend.py (ADR 0055, P4b B1) so that the reader's key (page_key.py) and
signature.py do not depend on the pattern path's legend module; legend.py imports it back. It lives in
its own module because page_key imports signature, and signature needs this: in page_key it would be an
import cycle.
"""

from core.config.settings import LabelBeside
from core.models.blocks import BBox, Page, Word

_G = LabelBeside()  # the distances, in points (core/config; VERIFY there)


def plain_words(page: Page) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0]


def _line_after(words: list[Word], first: Word) -> list[Word]:
    """`first` plus the words continuing on its line, left to right, until a gap."""
    same = sorted(
        (
            w
            for w in words
            if abs(w.box.cy - first.box.cy) <= _G.same_line and w.box.x0 >= first.box.x0
        ),
        key=lambda w: w.box.x0,
    )
    out = [same[0]]
    for w in same[1:]:
        if w.box.x0 - out[-1].box.x1 > _G.join:
            break
        out.append(w)
    return out


def label_after(words: list[Word], anchor: BBox) -> tuple[str, list[BBox]] | None:
    """The label to the right of a swatch or glyph, with one continuation line below it."""
    near = [
        w
        for w in words
        if abs(w.box.cy - anchor.cy) <= max(anchor.h, _G.min_row)
        and -_G.left_slack <= w.box.x0 - anchor.x1 <= _G.near
    ]
    if not near:
        return None
    first = min(near, key=lambda w: w.box.x0)
    line = _line_after(words, first)
    parts, boxes = [w.text for w in line], [w.box for w in line]
    below = [
        w
        for w in words
        if abs(w.box.x0 - first.box.x0) <= _G.cont_x
        and -_G.cont_above <= w.box.y0 - line[0].box.y1 <= _G.cont_below
        and w.box.y0 > line[0].box.y0 + _G.cont_down
        and w not in line
    ]
    if below:
        cont = _line_after(words, min(below, key=lambda w: w.box.y0))
        parts += [w.text for w in cont]
        boxes += [w.box for w in cont]
    return " ".join(parts), boxes
