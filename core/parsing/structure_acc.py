"""PROTOTYPE (combined reading trial, plan 2026-12-13): the accumulator the structure checks share, and the
one test every piece of text must pass: its runs exist, are unused, and flow. Pure."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from core.models.blocks import BBox
from core.parsing.page_index import PageIndex
from core.parsing.structure_types import Reject

GAP_LINES = 1.5  # a following line of the same text starts within this many line heights
SIDE_GAP = 2.0  # a run beside the last on one line starts within this many line heights


@dataclass
class Acc:
    """What one check pass has accepted so far."""

    index: PageIndex
    used: set[str] = field(default_factory=set)
    rejected: list[Reject] = field(default_factory=list)

    def boxes(self, ids: Sequence[str]) -> list[BBox] | None:
        runs = [self.index.run(i) for i in ids]
        return None if any(r is None for r in runs) else [r.box for r in runs if r is not None]

    def reject(self, what: str, reason: str) -> None:
        self.rejected.append(Reject(what, reason))


def flows(boxes: Sequence[BBox]) -> bool:
    """True when each box continues the text before it: beside it on the line, or on a line below."""
    for i in range(1, len(boxes)):
        prev, nxt = boxes[i - 1], boxes[i]
        h = max(prev.h, nxt.h, 1.0)
        beside = abs(nxt.y0 - prev.y0) <= 0.5 * h and -2.0 <= nxt.x0 - prev.x1 <= SIDE_GAP * h
        top = min(b.x0 for b in boxes[:i])
        right = max(b.x1 for b in boxes[:i])
        below = nxt.y0 >= prev.y0 + 0.3 * h and nxt.y0 - prev.y1 <= GAP_LINES * h
        under = nxt.x0 < right and nxt.x1 > top
        if not (beside or (below and under)):
            return False
    return True


def take(
    acc: Acc,
    what: str,
    ids: Sequence[str],
    reuse: frozenset[str] = frozenset(),
    must_flow: bool = True,
) -> bool:
    """Accept `ids` as one text if they exist, are unused (bar `reuse`) and flow; else reject.
    A table cell need not flow (a cell may hold a list in two columns): `must_flow=False`."""
    where = f"{what} {list(ids)[:4]}"
    boxes = acc.boxes(ids)
    if len(set(ids)) != len(ids):
        acc.reject(where, "run used twice")
        return False
    if not ids or boxes is None:
        acc.reject(
            where, f"no such run: {[i for i in ids if acc.index.run(i) is None] or 'none given'}"
        )
        return False
    if must_flow and not flows(boxes):
        acc.reject(where, "runs do not flow")
        return False
    if any(i in acc.used and i not in reuse for i in ids):
        acc.reject(where, "run used twice")
        return False
    acc.used.update(ids)
    return True
