"""PROTOTYPE (combined reading trial, plan 2026-12-13): neighbour checks on a page's agreed structure.

Two readers can misplace an item the same way. These checks compare it with what is around it, using
only LiteParse's style and position, never a keyword:
- headings at one level look alike (bold, height); one that does not is flagged;
- an item whose own page shows a heading between it and the heading it was placed under (or, placed
  under an earlier page's heading, any heading of its column above it) is flagged.
Flags do not delete anything: they are what a person (or a judge model) looks at first. Pure."""

from collections import Counter
from collections.abc import Mapping, Sequence

from core.models.blocks import BBox
from core.parsing.page_index import PageIndex
from core.parsing.structure_types import Checked, Heading, Item, Reject


def _box(index: PageIndex, ids: Sequence[str]) -> BBox | None:
    boxes = [r.box for r in (index.run(i) for i in ids) if r is not None]
    if not boxes:
        return None
    out = boxes[0]
    for b in boxes[1:]:
        out = out.union(b)
    return out


def _style(index: PageIndex, h: Heading) -> tuple[bool, int] | None:
    run = index.run(h.runs[0]) if h.runs else None
    return None if run is None else (run.bold, round(run.box.h))


def _odd_styles(index: PageIndex, heads: Sequence[Heading]) -> list[Reject]:
    out = []
    for level in {h.level for h in heads}:
        styles = {h.id: _style(index, h) for h in heads if h.level == level}
        common = Counter(s for s in styles.values() if s is not None).most_common(1)
        if len(styles) < 3 or not common:
            continue
        out += [
            Reject(f"heading {hid}", "styled unlike its level")
            for hid, s in styles.items()
            if s != common[0][0]
        ]
    return out


def _ancestors(hid: str | None, heads: Mapping[str, Heading]) -> set[str]:
    out: set[str] = set()
    while hid is not None and hid not in out:
        out.add(hid)
        hid = heads[hid].parent if hid in heads else None
    return out


def _nearer(
    index: PageIndex, item: Item, here: Sequence[tuple[Heading, BBox]], heads: Mapping[str, Heading]
) -> bool:
    box = _box(index, item.runs)
    if box is None:
        return False
    above = [
        (box.y0 - hb.y1, h)
        for h, hb in here
        if hb.y1 <= box.y0 + 1.0 and hb.x0 < box.x1 and hb.x1 > box.x0
    ]
    if not above:
        return False
    nearest = min(above, key=lambda dh: dh[0])[1]
    return nearest.id not in _ancestors(
        item.parent, heads
    )  # the parent, or a heading above it, is fine


def check_context(
    index: PageIndex, outline: Sequence[Heading], checked: Checked
) -> tuple[Reject, ...]:
    """Flags on one page's agreed structure; `outline` is the document's outline headings."""
    heads = {h.id: h for h in (*outline, *checked.headings)}
    on_page = [h for h in heads.values() if h.page == index.page]
    flags = _odd_styles(index, on_page)
    here = [(h, b) for h in on_page if (b := _box(index, h.runs)) is not None]
    for item in checked.items:
        if _nearer(index, item, here, heads):
            flags.append(Reject(item.block, "a nearer heading sits above it"))
    return tuple(flags)
