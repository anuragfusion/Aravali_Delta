"""The structured side of a table row: what the chunker read per cell, and the rows made from it."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Condition:
    """A condition the document puts on a row, in the document's own words (ADR 0043). `kind` says
    where it came from: note (a footnote or a footer), restriction (printed inside the class label),
    partial_jurisdiction (the guide covers part of a state)."""

    kind: str
    text: str
    target_lob: str | None = None  # an unresolved note: the line(s) the note is about (ADR 0046)


@dataclass(frozen=True)
class Cell:
    """One populated table cell, as the chunker read it. `text` is the cell's own sentence, which is
    verbatim inside the chunk's text (it is the evidence of every row made from the cell)."""

    row_label: str
    column_label: str
    meaning: str  # the carrier's own label for the mark or colour, e.g. "Preferred"
    text: str
    page: int
    modifiers: tuple[str, ...] = ()
    condition: str | None = None  # a condition the page puts on every row (a class list's footer)
    restriction: str | None = None  # printed inside the class label: "Excl General Liability"
    printed_label: str | None = (
        None  # the class label as printed, when `row_label` is its core name
    )
    row_note: str | None = (
        None  # the matrix row's own note (ADR 0046 addendum); a class note is not
    )


@dataclass(frozen=True)
class AppetiteDraft:
    """One `appetite_rows` row before its chunk has an id: the delta engine adds the id, the scope
    and the authority when it writes the chunk."""

    lob_code: str
    class_label: str
    appetite: str  # target | acceptable | restricted | declined | unknown (ADR 0027)
    raw_label: str  # the carrier's own words, kept so a mapping can be corrected later
    confidence: float
    evidence: str
    page: int
    footnote: str | None = None
    restriction: str | None = None
    printed_label: str | None = None  # `class_label` is the core name a producer asks for
    unresolved: tuple[
        Condition, ...
    ] = ()  # notes whose scope is not known: shown, never a condition
    disclaimers: tuple[str, ...] = ()  # a note every row of the document carries (ADR 0046)
    excluded: tuple[str, ...] = ()  # states the row's own note says it does not apply in
    row_note: Condition | None = None  # the matrix row's note, where it applies (ADR 0046 addendum)
    # A page-reader row's provenance (ADR 0052): extractor, reader_version, level_source,
    # review_reason, lob_text. Empty on every pattern-path row, which is then written unchanged.
    reader: tuple[tuple[str, str | None], ...] = ()


@dataclass(frozen=True)
class Scope:
    """Where one row applies (ADR 0028 decision 5). `code` is a state, or None when none is stated or
    none could be filled in; `resolution` says which, and `excluded` is kept so a later verified
    reference value can re-expand a blocked exclusion."""

    code: str | None
    mode: str
    resolution: str  # expanded | blocked_on_reference | unknown
    excluded: tuple[str, ...] = ()
    partial: str | None = None  # the guide covers part of this state: the title's own words


@dataclass(frozen=True)
class LegendEntry:
    """What `can_express_decline` needs of a legend entry: whether it rates (a level) or only
    modifies (a "+" or a "*"), and the level the wording table gave it, None when unmapped."""

    role: str  # rating | modifier
    level: str | None
