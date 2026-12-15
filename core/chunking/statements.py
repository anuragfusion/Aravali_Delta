"""One populated cell -> one standalone statement. A blank cell yields NOTHING: absence of a mark
is not a decline (invariant 17: a missing value is never read as false).

# VERIFY: that a blank cell means "nothing stated" in every guide. No carrier has confirmed it
# (docs/verify.md); a guide that uses blank for "declined" would need a different reading.
"""

from core.chunking.legend import entry_for
from core.models.tables import Mark, Matrix, Row, Statement


def _meaning(m: Matrix, mark: Mark) -> str:
    entry = entry_for(m.legend, mark)
    assert entry is not None  # a quarantined matrix is never linearised
    return entry.label


# VERIFY: a label that starts with one of these qualifies the segment beside it (Chubb 2026 p2 "Oil and
# Gas | except Pipeline Operations"); not confirmed for any other carrier (docs/verify.md, ADR 0036)
QUALIFIERS = ("except", "excluding")


def qualified_label(section: str, label: str) -> str:
    """The class a row stands for. 'except Pipeline Operations' means nothing without the segment it
    qualifies, so only then is the segment part of the label; an ordinary label is left as it is.
    The vision reader (ADR 0038) calls this too, so both readers give one string."""
    first = label.split(" ", 1)[0].lower().rstrip(":,")
    return f"{section} {label}" if section and first in QUALIFIERS else label


def _row_label(r: Row) -> str:
    return qualified_label(r.section, r.label)


def _text(m: Matrix, row: int, col: int, meaning: str, mods: tuple[str, ...]) -> str:
    r = m.rows[row]
    head = " - ".join(x for x in (m.caption, r.section, r.label, r.code, m.columns[col]) if x)
    parts = [f"{head}: {meaning}."]
    parts += [f"{mod}." for mod in mods]
    if r.detail:
        parts.append(f"Class note: {r.detail}")
    if r.note:
        parts.append(f"Row note: {r.note}")
    return " ".join(parts)


def linearise(m: Matrix) -> list[Statement]:
    """Statements for a trusted matrix; none for a quarantined one."""
    if m.is_quarantined:
        return []
    out = []
    unread = set(m.unread)
    for c in m.cells:
        if (c.row, c.col) in unread:  # a word beside the mark: never read (ADR 0065)
            continue
        meaning = _meaning(m, c.mark)
        out.append(
            Statement(
                _text(m, c.row, c.col, meaning, c.modifiers),
                c.row,
                c.col,
                _row_label(m.rows[c.row]),
                m.columns[c.col],
                meaning,
                m.page,
                c.mark.box,
                c.modifiers,
            )
        )
    return out
