"""Page furniture (ADR 0050, parser plan F5): which repeated runs on one page are left out of its prose.

Text on enough of a document's pages (`boilerplate` in core/chunking/document.py) used to be dropped
wherever it sat, which also cut repeated sentences, heading words and table cells out of the pages
they belong to. Furniture is now the repeated text in a page's margins: whole lines peeled from the
top and the bottom of the page while every run on them recurs. Body text stays where it is.

One exception keeps the old rule: a line that carries a repeated mark (a lone character, or a run with
no letter or digit) is a row of a grid whose marks prose cannot read, because their meaning is a
colour or a column (Penn National colours its bullets, AmTrust its squares). Its repeated runs stay
out with the marks: left alone, "NA" would read as the whole row's answer. Reading those grids as
tables is for the table readers, not prose; which track takes them is open (parser plan D9).

Pure; imports nothing from core.chunking.
"""

import re
from collections.abc import Sequence

from core.models.blocks import Word
from core.parsing.prose import TextLine, text_lines

_NUMBER = re.compile(r"\d+")


def number_shape(text: str) -> str:
    """'Page 7 of 25' -> 'Page # of #': a footer whose page number changes still repeats."""
    return _NUMBER.sub("#", text.strip())


def is_mark(text: str, repeated: frozenset[str]) -> bool:
    """A repeated bullet, tick or grid mark: one character, or no letter or digit."""
    s = text.strip()
    return s in repeated and (len(s) == 1 or not any(ch.isalnum() for ch in s))


def _recurs(w: Word, repeated: frozenset[str], numbered: frozenset[str]) -> bool:
    s = w.text.strip()
    return s in repeated or not any(ch.isalpha() for ch in s) or number_shape(s) in numbered


def _margins(lines: Sequence[TextLine], repeated: frozenset[str], numbered: frozenset[str]) -> set[int]:  # fmt: skip
    """The lines peeled from the top and from the bottom of the page while every run on them recurs."""
    recurs = [all(_recurs(w, repeated, numbered) for w in ln.words) for ln in lines]
    top = next((i for i, r in enumerate(recurs) if not r), len(recurs))
    bottom = next((i for i in range(len(recurs) - 1, top - 1, -1) if not recurs[i]), top - 1) + 1
    return set(range(top)) | set(range(bottom, len(lines)))


def page_furniture(
    words: Sequence[Word], repeated: frozenset[str], numbered: frozenset[str]
) -> frozenset[Word]:
    """`words` are the runs prose reads on one page; `repeated` is the text found on enough of the
    document's pages and `numbered` the same with its numbers masked. Returns the runs to leave out."""
    if not repeated:
        return frozenset()
    lines = text_lines([w for w in words if w.text.strip()])
    margins = _margins(lines, repeated, numbered)
    return frozenset(
        w
        for i, ln in enumerate(lines)
        if i in margins or any(is_mark(x.text, repeated) for x in ln.words)
        for w in ln.words
        if w.text.strip() in repeated
    )
