"""Table cells to appetite rows, in code (ADR 0027). No model is asked anything.

A cell's own words are looked up in the owner-confirmed wording table; a word that is not there, a
carrier that has no table, and a cell marked twice all give `unknown`, with the carrier's label kept.
A column that names no known line of business gives no row (a row needs a line) and is reported.
Every row carries the cell's own sentence as evidence, checked to be inside the chunk's text.
"""

from collections.abc import Sequence
from dataclasses import replace

from core.enrichment.note_scope import (
    NoteScope,
    StarLine,
    disclaimer_texts,
    note_scope,
    row_note_scope,
)
from core.enrichment.wording import (
    BOTH_MARKS,
    E_AND_O_MODIFIER,
    LEVELS,
    LOBS,
    UNKNOWN_CONFIDENCE,
    column_key,
    norm,
)
from core.models.appetite import AppetiteDraft, Cell, Condition, Scope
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


def _star_lines(chunks: list[IncomingChunk]) -> dict[int | None, list[StarLine]]:
    """Per page, the lines that begin with "*" (a footer is its own chunk, not in the row's). The
    states a chunk's enricher read as excluded belong to a line only when the chunk's evidence IS that
    line: another sentence's exclusions are not the line's."""
    found: dict[int | None, list[StarLine]] = {}
    for c in chunks:
        span = norm(((c.provenance.get("jurisdiction_mode") or {}).get("evidence_span")) or "")
        for ln in (x.strip() for x in c.text.split("\n") if x.startswith("*")):
            same = bool(span) and span.rstrip(". ") in norm(ln)
            found.setdefault(c.page_start, []).append(
                StarLine(ln, tuple(c.jurisdiction_exclusions) if same else ())
            )
    return found


def _draft(cell: Cell, lob: str, level: str, conf: float, ns: NoteScope | None) -> AppetiteDraft:
    starred = ns is not None
    ns = ns or NoteScope()
    footnote = cell.condition or (ns.note.text if ns.note else None)
    confidence = max(MIN_CONFIDENCE, conf - STAR_PENALTY) if starred else conf
    # VERIFY: a class's restriction travels on every line's row, not BOP only (docs/verify.md)
    return AppetiteDraft(
        lob, cell.row_label.replace("*", "").strip(), level, cell.meaning,
        round(confidence, 2), cell.text, cell.page, footnote, cell.restriction, cell.printed_label,
        (ns.unresolved,) if ns.unresolved else (), (), ns.note.exclusions if ns.note else (),
    )  # fmt: skip


def _with_row_note(
    d: AppetiteDraft, note: str | None, columns: list[tuple[str, tuple[str, ...]]], disclaimed: bool
) -> AppetiteDraft:
    """The matrix row's own note on a draft (ADR 0046 addendum). The star footnote is not touched."""
    if not note:
        return d
    if disclaimed:  # every row of the document carries it: it tells no row from another
        return replace(d, disclaimers=(*d.disclaimers, note))
    rs = row_note_scope(d.lob_code, note, columns)
    unresolved = (*d.unresolved, *filter(None, (rs.unresolved, rs.acronym)))
    return replace(d, row_note=rs.condition, unresolved=unresolved)


def map_cells(
    chunk: IncomingChunk,
    carrier: str | None,
    stars: Sequence[StarLine] = (),
    disclaimed: frozenset[str] = frozenset(),
) -> tuple[tuple[AppetiteDraft, ...], tuple[str, ...]]:
    """The rows a table-row chunk states, and what was skipped (a column with no line, a cell whose
    sentence is not in the chunk). A starred cell's note is resolved by `note_scope` (ADR 0046)."""
    drafts: list[AppetiteDraft] = []
    skipped: list[str] = []
    mapped = [(cell, _lobs(cell)) for cell in chunk.cells if cell.text in chunk.text]
    chunk_lobs = frozenset(lob for _, lobs in mapped for lob in lobs)
    columns = [(c.column_label, lobs) for c, lobs in mapped if lobs]
    for cell in chunk.cells:
        if cell.text not in chunk.text:
            skipped.append(f"evidence not in chunk: {cell.column_label}")
            continue
        lobs = _lobs(cell)
        if not lobs:
            skipped.append(cell.column_label)
            continue
        level, conf = level_for(cell.meaning, carrier)
        starred = cell.row_label.rstrip().endswith("*") or cell.column_label.rstrip().endswith("*")
        drafts += [
            _with_row_note(
                _draft(cell, lob, level, conf, note_scope(lob, chunk_lobs, stars) if starred else None),
                cell.row_note, columns, cell.row_note in disclaimed,
            )
            for lob in lobs
        ]  # fmt: skip
    return tuple(drafts), tuple(skipped)


def _split_disclaimers(chunks: list[IncomingChunk]) -> list[IncomingChunk]:
    """A note every row of the document carries tells no row from another: it moves from the rows'
    conditions to `disclaimers` (ADR 0046)."""
    rows = [(d.class_label, d.footnote) for c in chunks for d in c.appetite]
    texts = disclaimer_texts(rows)
    if not texts:
        return chunks
    return [
        replace(
            c,
            appetite=tuple(
                replace(d, footnote=None, disclaimers=(*d.disclaimers, d.footnote))
                if d.footnote in texts
                else d
                for d in c.appetite
            ),
        )  # fmt: skip
        for c in chunks
    ]


def attach_appetite(
    chunks: list[IncomingChunk], carrier: str | None
) -> tuple[list[IncomingChunk], tuple[str, ...]]:
    """Set `appetite` on every table-row chunk. Returns the chunks and everything skipped."""
    out: list[IncomingChunk] = []
    skipped: list[str] = []
    stars = _star_lines(chunks)
    disclaimed = disclaimer_texts(
        [(x.row_label, x.row_note) for c in chunks if c.chunk_kind == "table_row" for x in c.cells]
    )
    for c in chunks:
        if c.chunk_kind != "table_row" or not c.cells:
            out.append(c)
            continue
        drafts, skips = map_cells(c, carrier, stars.get(c.page_start, []), disclaimed)
        out.append(replace(c, appetite=drafts))
        skipped += skips
    return _split_disclaimers(out), tuple(skipped)


def pattern_drafts(
    chunks: list[IncomingChunk], carrier: str | None, *, switched: bool
) -> list[IncomingChunk]:
    """The pattern path's drafts, or none for a source a person switched to the page reader: with no
    draft the reader's gate opens (ADR 0057). Every run that drafts rows calls this, never
    `attach_appetite` directly, so a switch holds in an ingest, a re-enrich and a backfill alike."""
    if switched:
        return list(chunks)
    return attach_appetite(chunks, carrier)[0]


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


def draft_scopes(c: IncomingChunk, d: AppetiteDraft) -> tuple[tuple[Scope, ...], Condition | None]:
    """The scopes one draft is written with. A row whose own note says where it does not apply, in a
    chunk that states no where, is `explicit_exclusion` with those states: they were read, and "we
    cannot expand it yet" is not "nothing is known". Against states the chunk does state, the two are
    not merged by guessing: the chunk's stay, and the exclusion is returned as an unresolved note."""
    base = scopes(c)
    if not d.excluded:
        return base, None
    if all(s.mode == "unknown" for s in base):
        return (Scope(None, "explicit_exclusion", "blocked_on_reference", d.excluded),), None
    return base, Condition("exclusion_not_applied", d.footnote or "", d.lob_code)
