"""Where a note applies (ADR 0046). Pure: no IO, no model, and no carrier named; the shape of a note
decides, never who printed it.

A starred cell points at the document's own "*" line. That line is the row's condition only if it is
about this row: it names this row's line, or it names none. A note about another line is a fact about
that line, never a condition on this one. A star that cannot be resolved (no "*" line, or several) is
`unresolved`: shown with its reason, never guessed and never dropped (the schema's `ambiguous`).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from core.enrichment.wording import LOB_NAMES
from core.models.appetite import Condition

STAR_WITHOUT_NOTE = "star_without_note"
SEVERAL_STAR_NOTES = "several_star_notes"
NAMES_ANOTHER_LINE = "note_names_another_line"
# VERIFY: a note on every row of a document is a disclaimer, and a document needs two classes before
# "every row" says anything (docs/verify.md, ADR 0046)
MIN_CLASSES = 2

_CODES = {c: re.compile(rf"\b{c}\b") for c in LOB_NAMES}  # the codes are printed in capitals
_NAMES = {c: re.compile(rf"\b{re.escape(n.lower())}\b", re.I) for c, n in LOB_NAMES.items()}
_NAMES["WC"] = re.compile(r"\bworkers['’]? comp(?:ensation)?\b", re.I)
_NAMES["UMB"] = re.compile(r"\bumbrella\b", re.I)
_NAMES["GL"] = re.compile(r"\bgeneral liability\b", re.I)
_NAMES["AUTO"] = re.compile(r"\b(?:commercial |business )?auto\b", re.I)


@dataclass(frozen=True)
class StarLine:
    """One "*" line of the page, and the states the enricher read as excluded from that same line."""

    text: str
    exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class NoteScope:
    note: StarLine | None = None  # this row's condition
    unresolved: Condition | None = None  # `ambiguous`: shown, with the reason


def lobs_named(text: str) -> frozenset[str]:
    return frozenset(c for c in LOB_NAMES if _CODES[c].search(text) or _NAMES[c].search(text))


def note_scope(lob: str, chunk_lobs: frozenset[str], lines: Sequence[StarLine]) -> NoteScope:
    """What a starred cell's note is for this row. `chunk_lobs` are the lines the chunk has a row for:
    a note about one of those is carried by that row."""
    if not lines:
        return NoteScope(unresolved=Condition(STAR_WITHOUT_NOTE, ""))
    if len(lines) > 1:  # which star points at which line is not the page's statement
        return NoteScope(unresolved=Condition(SEVERAL_STAR_NOTES, " ".join(x.text for x in lines)))
    (line,) = lines
    named = lobs_named(line.text)
    if not named or lob in named:
        return NoteScope(note=line)
    if named & chunk_lobs:
        return NoteScope()  # about a line this chunk has a row for: that row carries it
    return NoteScope(unresolved=Condition(NAMES_ANOTHER_LINE, line.text, ",".join(sorted(named))))


def disclaimer_texts(rows: Sequence[tuple[str, str | None]]) -> frozenset[str]:
    """(class, note) per row of ONE document. A note that every row carries tells no row from another:
    it is a disclaimer, not a condition. Under two classes the rate says nothing, so none is."""
    if len({c for c, _ in rows}) < MIN_CLASSES:
        return frozenset()
    texts = {t for _, t in rows}
    (only,) = texts if len(texts) == 1 else (None,)
    return frozenset({only}) if only else frozenset()
