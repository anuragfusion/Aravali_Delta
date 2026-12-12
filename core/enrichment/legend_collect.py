"""Every printed wording `level_for` would look up for a document, as legend candidates (ADR 0050, W1).

Pure. The level is NOT here: a candidate has no level field, a person confirms it later. Text that
code composes and the page does not print ("Both marks are shown: ...") is never collected. A glyph
modifier ("+", "*" in `Legend.glyphs`) modifies and rates nothing, so it is not a level entry.
"""

from collections.abc import Iterable, Sequence

from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.wording import BOTH_MARKS, norm
from core.models.ingest import IncomingChunk
from core.models.tables import Legend


def _printed(wording: str) -> bool:
    return bool(wording.strip()) and not norm(wording).startswith(BOTH_MARKS)


def _from_legends(legends: Iterable[Legend]) -> list[LegendCandidate]:
    out: dict[tuple[int, str | None, str], LegendCandidate] = {}
    for lg in legends:
        for e in lg.entries:
            if _printed(e.label):
                mark = e.symbol or None
                out.setdefault(
                    (lg.page, mark, e.label),
                    LegendCandidate(lg.page, "legend", mark, False, e.label, e.label),
                )
    return list(out.values())


def collect_legend_candidates(
    chunks: Sequence[IncomingChunk], legends: Iterable[Legend]
) -> tuple[LegendCandidate, ...]:
    """Legend entries first (one per page, mark and wording), then each cell meaning no legend entry
    already prints, once, on the first page it is seen (a cell carries no mark of its own)."""
    out = _from_legends(legends)
    seen = {c.wording for c in out}
    for c in chunks:
        for cell in c.cells if c.chunk_kind == "table_row" else ():
            if cell.meaning not in seen and _printed(cell.meaning):
                seen.add(cell.meaning)
                out.append(
                    LegendCandidate(cell.page, "legend", None, False, cell.meaning, cell.meaning)
                )
    return tuple(out)
