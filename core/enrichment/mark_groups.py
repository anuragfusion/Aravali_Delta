"""Mark groups for the tables reader (ADR 0058 option 1, owner 2026-12-17).

A mark cell's value is the GROUP of its measured mark: the same glyph and colour, or a drawn mark of the
same colour and rendered ink (in steps of Settings.mark_ink_step). Each group is queued once per document
as a `mark` entry; a person confirms what it means, seeing example cells. No legend geometry is read.
"""

from collections.abc import Mapping, Sequence
from math import floor

from core.chunking.signature import Signature
from core.enrichment.grid_rows import CellMeaning
from core.enrichment.legend_candidates import LegendCandidate

KIND = "mark"
PREFIX = "mark "


def mark_key(sig: Signature, step: float | None) -> str | None:
    """The group a measured signature belongs to, as the confirm entry's wording (it survives `norm`:
    symbols are spelled as code points). A drawn mark needs an ink step (None: fail closed)."""
    colour = sig.colour or "none"
    if sig.glyph is not None:
        return f"{PREFIX}glyph {' '.join(f'u{ord(ch):04x}' for ch in sig.glyph)} {colour}"
    if step is None or sig.ink is None:
        return None
    return f"{PREFIX}drawn {colour} ink {floor(sig.ink / step + 0.5)}"


def _example(page: int, c: CellMeaning) -> str:
    return f"p{page} '{c.label}' under '{c.header}'"


def mark_entries(cells: Mapping[int, Sequence[CellMeaning]]) -> tuple[LegendCandidate, ...]:
    """One `mark` entry per group in the document, on the page it is first seen. The evidence names
    how many cells it holds and its first and last example cell, for the person confirming it."""
    seen: dict[str, list[tuple[int, CellMeaning]]] = {}
    for page in sorted(cells):
        for c in cells[page]:
            if c.wording and c.wording.startswith(PREFIX):
                seen.setdefault(c.wording, []).append((page, c))
    out = []
    for key, hits in seen.items():
        ends = dict.fromkeys(_example(p, c) for p, c in (hits[0], hits[-1]))
        evidence = f"{len(hits)} cells; e.g. " + "; ".join(ends)
        out.append(LegendCandidate(hits[0][0], KIND, None, False, key, evidence))
    return tuple(out)
