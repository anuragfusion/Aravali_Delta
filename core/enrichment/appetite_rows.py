"""Table cells to appetite rows, in code (ADR 0027). No model is asked anything.

A cell's own words are looked up in the owner-confirmed wording table; a word that is not there, a
carrier that has no table, and a cell marked twice all give `unknown`, with the carrier's label kept.
A column that names no known line of business gives no row (a row needs a line) and is reported.
Every row carries the cell's own sentence as evidence, checked to be inside the chunk's text.
"""

from dataclasses import replace

from core.enrichment.wording import (
    BOTH_MARKS,
    E_AND_O_MODIFIER,
    LEVELS,
    LOBS,
    UNKNOWN_CONFIDENCE,
    column_key,
    norm,
)
from core.models.appetite import AppetiteDraft, Cell, Scope
from core.models.ingest import IncomingChunk

EXCLUDING = ("all_except", "explicit_exclusion")
STAR_PENALTY = 0.1  # a starred row or column carries a footnote the level does not capture
MIN_CONFIDENCE = 0.1


def level_for(meaning: str, carrier: str | None) -> tuple[str, float]:
    label = norm(meaning)
    if label.startswith(BOTH_MARKS):
        return "unknown", UNKNOWN_CONFIDENCE
    return LEVELS.get(norm(carrier or ""), {}).get(label, ("unknown", UNKNOWN_CONFIDENCE))


def _lobs(cell: Cell) -> tuple[str, ...]:
    codes = LOBS.get(column_key(cell.column_label), ())
    if codes and E_AND_O_MODIFIER in cell.modifiers:
        return (*codes, "EO")
    return codes


def _notes(chunk: IncomingChunk, stars: str | None) -> str | None:
    """What a starred cell's star points at: the page's own "*..." line, else the table notes."""
    lines = [ln for ln in chunk.text.split("\n") if ln.startswith("Table note:")]
    return stars or " ".join(lines) or None


def _star_lines(chunks: list[IncomingChunk]) -> dict[int | None, str]:
    """Per page, the lines that begin with "*" (a footer is its own chunk, not in the row's)."""
    found: dict[int | None, list[str]] = {}
    for c in chunks:
        found.setdefault(c.page_start, []).extend(
            ln.strip() for ln in c.text.split("\n") if ln.startswith("*")
        )
    return {p: " ".join(v) for p, v in found.items() if v}


def _draft(cell: Cell, lob: str, level: str, conf: float, notes: str | None) -> AppetiteDraft:
    starred = cell.row_label.rstrip().endswith("*") or cell.column_label.rstrip().endswith("*")
    footnote = cell.condition or (notes if starred else None)
    confidence = max(MIN_CONFIDENCE, conf - STAR_PENALTY) if starred else conf
    # VERIFY: a class's restriction travels on every line's row, not BOP only (docs/verify.md)
    return AppetiteDraft(
        lob, cell.row_label.replace("*", "").strip(), level, cell.meaning,
        round(confidence, 2), cell.text, cell.page, footnote, cell.restriction, cell.printed_label,
    )  # fmt: skip


def map_cells(
    chunk: IncomingChunk, carrier: str | None, stars: str | None = None
) -> tuple[tuple[AppetiteDraft, ...], tuple[str, ...]]:
    """The rows a table-row chunk states, and what was skipped (a column with no line, a cell whose
    sentence is not in the chunk)."""
    drafts: list[AppetiteDraft] = []
    skipped: list[str] = []
    notes = _notes(chunk, stars)
    for cell in chunk.cells:
        if cell.text not in chunk.text:
            skipped.append(f"evidence not in chunk: {cell.column_label}")
            continue
        lobs = _lobs(cell)
        if not lobs:
            skipped.append(cell.column_label)
            continue
        level, conf = level_for(cell.meaning, carrier)
        drafts += [_draft(cell, lob, level, conf, notes) for lob in lobs]
    return tuple(drafts), tuple(skipped)


def attach_appetite(
    chunks: list[IncomingChunk], carrier: str | None
) -> tuple[list[IncomingChunk], tuple[str, ...]]:
    """Set `appetite` on every table-row chunk. Returns the chunks and everything skipped."""
    out: list[IncomingChunk] = []
    skipped: list[str] = []
    stars = _star_lines(chunks)
    for c in chunks:
        if c.chunk_kind != "table_row" or not c.cells:
            out.append(c)
            continue
        drafts, skips = map_cells(c, carrier, stars.get(c.page_start))
        out.append(replace(c, appetite=drafts))
        skipped += skips
    return out, tuple(skipped)


def scopes(chunk: IncomingChunk) -> tuple[Scope, ...]:
    """The rows' scope. Only a stated or an already-expanded list becomes states; anything else is one
    row with no state (invariant 2). An exclusion nobody expanded is never "all states"."""
    mode = chunk.jurisdiction_mode
    states = chunk.jurisdictions
    resolution = (chunk.provenance.get("scope_resolution") or {}).get("value")
    excluded = tuple(chunk.jurisdiction_exclusions)
    if mode == "explicit_inclusion" and states:
        partial = (chunk.provenance.get("jurisdiction_partial") or {}).get("value")
        return tuple(Scope(c, mode, "expanded", partial=partial) for c in states)
    if mode in EXCLUDING:
        if states and resolution == "expanded":
            return tuple(Scope(c, mode, "expanded", excluded) for c in states)
        if not states and resolution == "blocked_on_reference":
            return (Scope(None, mode, "blocked_on_reference", excluded),)
        return (Scope(None, "unknown", "unknown", excluded),)
    if mode == "varies_unspecified":
        return (Scope(None, mode, "unknown"),)
    return (Scope(None, "unknown", "unknown"),)
