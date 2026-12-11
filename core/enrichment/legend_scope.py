"""Rule C: a legend printed once applies to the whole document (ADR 0050, "Document scope").

Pure: no IO, no model, no database. Only entries of kind "legend" are document-wide. Entries of kind
"heading" are ignored here: a heading's level belongs to its own page or section.

Entries are grouped by a KEY. By default the key is the printed mark, and an entry with no mark, or
whose mark is a hint (an image description), goes to `unmatched` for the reviewer. With `key_of` the
key is whatever the caller MEASURED (a core.chunking.signature.Signature): a hint or markless entry is
then excluded only when `key_of` returns None, i.e. when no swatch was measured beside it. The hint
text itself is never used to match (owner ruling). One distinct wording
resolves the mark; its level is the confirmed level, or None (unknown, never false). Different
wordings for one mark, or two different confirmed levels for one wording, are a conflict: the level
is None, every wording is kept with its page, and none is picked. A mark in no entry is absent; the
consumer reads absence as unknown with reason NO_LEGEND.
"""

from collections.abc import Callable, Hashable, Mapping, Sequence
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
    marks: Mapping[Hashable, MarkMeaning]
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


def _printed_mark(e: StoredLegendEntry) -> Hashable | None:
    return None if e.mark is None or e.mark_is_hint else e.mark


def scope_legend(
    entries: Sequence[StoredLegendEntry],
    key_of: Callable[[StoredLegendEntry], Hashable | None] | None = None,
) -> DocumentLegend:
    key_for = key_of or _printed_mark
    groups: dict[Hashable, list[StoredLegendEntry]] = {}
    unmatched: list[StoredLegendEntry] = []
    for e in entries:
        if e.kind != "legend":
            continue
        key = key_for(e)
        if key is None:
            unmatched.append(e)
        else:
            groups.setdefault(key, []).append(e)
    return DocumentLegend({k: _meaning(g) for k, g in groups.items()}, tuple(unmatched))


def level_for_key(scope: DocumentLegend, key: Hashable) -> LevelResult:
    meaning = scope.marks.get(key)
    if meaning is None:
        return LevelResult(None, NO_LEGEND)
    return LevelResult(meaning.level, meaning.reason)


def level_for_mark(scope: DocumentLegend, mark: str) -> LevelResult:
    return level_for_key(scope, mark)
