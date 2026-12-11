"""Rule C: a legend printed once applies to the whole document (ADR 0050, "Document scope").

Pure: no IO, no model, no database. Only entries of kind "legend" are document-wide. Entries of kind
"heading" are ignored here: a heading's level belongs to its own page or section.

An entry with no mark, or whose mark is a hint (an image description), can never be matched to a
cell: it goes to `unmatched` for the reviewer. Entries are grouped by mark. One distinct wording
resolves the mark; its level is the confirmed level, or None (unknown, never false). Different
wordings for one mark, or two different confirmed levels for one wording, are a conflict: the level
is None, every wording is kept with its page, and none is picked. A mark in no entry is absent; the
consumer reads absence as unknown with reason NO_LEGEND.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from core.models.legend import StoredLegendEntry

NO_LEGEND = "no_legend"
LEGEND_CONFLICT = "legend_conflict"
LEVEL_CONFLICT = "level_conflict"
UNCONFIRMED = "unconfirmed"


@dataclass(frozen=True)
class MarkMeaning:
    wordings: tuple[tuple[str, int], ...]  # (wording, page), sorted, no duplicates
    level: str | None
    reason: str | None


@dataclass(frozen=True)
class DocumentLegend:
    marks: Mapping[str, MarkMeaning]
    unmatched: tuple[StoredLegendEntry, ...]


class LevelResult(NamedTuple):
    level: str | None
    reason: str | None


def _meaning(group: list[StoredLegendEntry]) -> MarkMeaning:
    wordings = tuple(sorted({(e.wording, e.page) for e in group}, key=lambda w: (w[1], w[0])))
    if len({e.wording for e in group}) > 1:
        return MarkMeaning(wordings, None, LEGEND_CONFLICT)
    levels = {e.level for e in group if e.level is not None}
    if len(levels) > 1:
        return MarkMeaning(wordings, None, LEVEL_CONFLICT)
    if not levels:
        return MarkMeaning(wordings, None, UNCONFIRMED)
    return MarkMeaning(wordings, levels.pop(), None)


def scope_legend(entries: Sequence[StoredLegendEntry]) -> DocumentLegend:
    groups: dict[str, list[StoredLegendEntry]] = {}
    unmatched: list[StoredLegendEntry] = []
    for e in entries:
        if e.kind != "legend":
            continue
        if e.mark is None or e.mark_is_hint:
            unmatched.append(e)
        else:
            groups.setdefault(e.mark, []).append(e)
    return DocumentLegend({m: _meaning(g) for m, g in groups.items()}, tuple(unmatched))


def level_for_mark(scope: DocumentLegend, mark: str) -> LevelResult:
    meaning = scope.marks.get(mark)
    if meaning is None:
        return LevelResult(None, NO_LEGEND)
    return LevelResult(meaning.level, meaning.reason)
