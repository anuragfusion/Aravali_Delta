"""The structured side of a table row: what the chunker read per cell, and the rows made from it."""

from dataclasses import dataclass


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
