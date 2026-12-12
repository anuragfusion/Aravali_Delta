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
from typing import Literal

from core.enrichment.wording import LOB_NAMES
from core.models.appetite import Condition
from seeds.jurisdictions import CA_PROVINCES, CA_TERRITORIES, US_DISTRICT, US_STATES, US_TERRITORIES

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


ROW_NOTE = "row_note"
ROW_NOTE_SEVERAL = "row_note_several_lines"
# a line step 1 left out: never silently dropped, shown and counted (owner ruling 2026-12-12)
SCOPED_TO_OTHER_LINE = "note_scoped_to_other_line"
# a note with no letter or digit is a reference to text printed elsewhere, never a condition (owner
# ruling 2026-12-12; docs/verify.md): the row_note twin of star_without_note
MARKER_WITHOUT_MEANING = "marker_without_meaning"
# a measurement, never scope (owner ruling 2026-12-12, ADR 0046): an uppercase acronym in a note that
# is the initials of one of the row's own column headers but did not match step 1
UNMATCHED_ACRONYM = "row_note_unmatched_acronym"
_ACRONYM = re.compile(r"(?<![A-Za-z&/])[A-Z][A-Z&/]*[A-Z](?![A-Za-z&/])")
_JURISDICTION_CODES = frozenset(
    {*US_STATES, *US_DISTRICT, *US_TERRITORIES, *CA_PROVINCES, *CA_TERRITORIES}
)
RowNoteOutcome = Literal["column", "several", "all_lines", "another_line", "marker", "no_note"]


@dataclass(frozen=True)
class RowNoteScope:
    """`outcome` is the step taken (ADR 0046 addendum 2026-12-12); `condition` is what THIS line's row
    carries (None when the note is about another of the row's lines); `unresolved` is step 2's note."""

    outcome: RowNoteOutcome
    condition: Condition | None = None
    unresolved: Condition | None = None
    acronym: Condition | None = None  # a count of what step 1 left unmatched, never scope


def _initials(label: str) -> str:
    text = re.sub(r"\([^)]*\)", " ", label).translate(str.maketrans("", "", "*'’"))
    return "".join(w[0].upper() for w in re.split(r"[\s/-]+", text) if w)


def _unmatched_acronym(note: str, columns: Sequence[tuple[str, Sequence[str]]]) -> Condition | None:
    """Tokens of `note` that are a prefix (2+) of a column header's initials; never a state code or
    one of the row's column codes."""
    codes = {c for _, cs in columns for c in cs}
    initials = [_initials(label) for label, _ in columns]
    found = sorted(
        {
            t
            for t in _ACRONYM.findall(note)
            if t not in _JURISDICTION_CODES
            and t not in codes
            and any(i.startswith(t) for i in initials)
        }
    )
    return Condition(UNMATCHED_ACRONYM, note, ",".join(found)) if found else None


def _names_column(note: str, label: str, codes: Sequence[str]) -> bool:
    phrase = " ".join(label.replace("*", " ").split())
    if phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", note, re.I):
        return True
    return any(_CODES[c].search(note) for c in codes if c in _CODES)


def row_note_scope(
    lob: str, note: str | None, columns: Sequence[tuple[str, Sequence[str]]]
) -> RowNoteScope:
    """Where a matrix row's own note applies, for the draft of `lob`. `columns` are this row's own
    populated columns: (printed header, the codes enrichment gives it). Pure; the shape of the note
    against the row decides, never who printed it.
    0. No letter or digit (a bare marker): an unresolved `marker_without_meaning` on every line.
    1. The note names one of the row's columns (header phrase or code): only that column's lines carry
       it; the others carry an unresolved `note_scoped_to_other_line`. Several: every line of the row,
       kind `row_note_several_lines`.
    2. Else a line (LOB_NAMES) outside the row's own: not a condition, an unresolved note.
    3. Else every line of the row.
    On 2 and 3 only, `acronym` marks a note acronym that is a column header's initials: a count, never
    scope."""
    if not note:
        return RowNoteScope("no_note")
    if not re.search(r"[^\W_]", note):
        return RowNoteScope("marker", unresolved=Condition(MARKER_WITHOUT_MEANING, note))
    named = [codes for label, codes in columns if _names_column(note, label, codes)]
    if len(named) > 1:
        return RowNoteScope("several", Condition(ROW_NOTE_SEVERAL, note))
    if named and lob in named[0]:
        return RowNoteScope("column", Condition(ROW_NOTE, note))
    if named:  # removing a note is worse than adding one: the other lines keep a visible mark
        mark = Condition(SCOPED_TO_OTHER_LINE, note, ",".join(named[0]))
        return RowNoteScope("column", unresolved=mark)
    outside = lobs_named(note) - {c for _, codes in columns for c in codes}
    if outside:
        other = Condition(NAMES_ANOTHER_LINE, note, ",".join(sorted(lobs_named(note))))
        return RowNoteScope(
            "another_line", unresolved=other, acronym=_unmatched_acronym(note, columns)
        )
    return RowNoteScope(
        "all_lines", Condition(ROW_NOTE, note), acronym=_unmatched_acronym(note, columns)
    )
