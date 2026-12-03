"""One populated cell -> one standalone statement. A blank cell yields NOTHING: absence of a mark
is not a decline (invariant 17: a missing value is never read as false).

# VERIFY: that a blank cell means "nothing stated" in every guide. No carrier has confirmed it
# (docs/verify.md); a guide that uses blank for "declined" would need a different reading.
"""

from core.chunking.legend import entry_for
from core.models.tables import Mark, Matrix, Statement


def _meaning(m: Matrix, mark: Mark) -> str:
    entry = entry_for(m.legend, mark)
    assert entry is not None  # a quarantined matrix is never linearised
    return entry.label


def _text(m: Matrix, row: int, col: int, meaning: str, mods: tuple[str, ...]) -> str:
    r = m.rows[row]
    head = " - ".join(x for x in (m.caption, r.section, r.label, m.columns[col]) if x)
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
    for c in m.cells:
        meaning = _meaning(m, c.mark)
        out.append(
            Statement(
                _text(m, c.row, c.col, meaning, c.modifiers),
                c.row,
                c.col,
                m.rows[c.row].label,
                m.columns[c.col],
                meaning,
                m.page,
                c.mark.box,
                c.modifiers,
            )
        )
    return out
