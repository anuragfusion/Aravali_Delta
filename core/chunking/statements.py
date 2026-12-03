"""One populated cell -> one standalone statement. A blank cell yields NOTHING: absence of a mark
is not a decline (invariant 17: a missing value is never read as false).

# VERIFY: that a blank cell means "nothing stated" in every guide. No carrier has confirmed it
# (docs/verify.md); a guide that uses blank for "declined" would need a different reading.
"""

from core.chunking.marks import same_colour
from core.models.tables import Matrix, Statement


def _meaning(m: Matrix, colour: str) -> str:
    assert m.legend is not None  # a quarantined matrix is never linearised
    return next(e.label for e in m.legend.entries if same_colour(colour, e.colour))


def _text(m: Matrix, row: int, col: int, meaning: str, mods: tuple[str, ...]) -> str:
    r = m.rows[row]
    parts = [f"{m.caption + ' - ' if m.caption else ''}{r.label} - {m.columns[col]}: {meaning}."]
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
        meaning = _meaning(m, c.mark.colour)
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
