"""Word gaps read from glyph advances, where the PDF set words apart by an offset and no space glyph
(ADR 0042). Pure: no IO, no model.

The parser runs such words together ("CustomComputerProgramming"). A text rule cannot undo that without
breaking real names (AmTrust, ezBOP, VoIP), so the decision is made from geometry only: the gap between
one glyph's advance and the next glyph's pen position. Anything that does not line up exactly is left
as the parser gave it.
"""

from collections.abc import Sequence

from core.models.blocks import Glyph

# VERIFY: measured over the corpus (11 PDFs, 21 Hartford guides, 261,278 gaps inside words): inside a
# word at most 0.08 em, between words set without a space glyph 0.103 em, nothing at all between 0.08
# and 0.10. The line sits in that empty band (docs/verify.md, ADR 0042).
_WORD_GAP = 0.09  # em: the glyph's own height


def respace(text: str, glyphs: Sequence[Glyph]) -> str:
    """`text` with a space wherever its glyphs sit more than `_WORD_GAP` apart and none is printed.
    Returns `text` unchanged unless its non-space characters are exactly the glyphs', in order."""
    inked = [g for g in glyphs if not g.char.isspace()]
    if not inked or "".join(g.char for g in inked) != "".join(text.split()):
        return text
    out: list[str] = []
    i = 0
    for ch in text:
        if ch.isspace():
            out.append(ch)
            continue
        if i and not out[-1].isspace():
            prev, cur = inked[i - 1].box, inked[i].box
            if cur.x0 - prev.x1 > _WORD_GAP * max(prev.h, cur.h):
                out.append(" ")
        out.append(ch)
        i += 1
    return "".join(out)
