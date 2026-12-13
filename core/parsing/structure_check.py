"""PROTOTYPE (combined reading trial, plan 2026-12-13): check a model's pointing against the page in code.

The model names LiteParse runs by id. Nothing it says is kept unless code can see it on the page:
- every id exists, and a run is used once (a table's group label may repeat down its rows);
- runs of one paragraph, item, label or heading flow: the next run sits on the same line right beside
  the last, or on a following line under it. A list read straight across two columns does not flow;
- content sits below its heading when the heading is on the same page;
- table cells sit in their own column and rows do not overlap; a mark is drawn where a cell says one
  is, and the same key entry is drawn the same way everywhere (`structure_tables`).
What fails is rejected and listed, never repaired. Pure: no IO, no model."""

from collections.abc import Mapping, Sequence

from core.parsing.page_index import PageIndex, Run, _is_symbol
from core.parsing.structure_acc import Acc, take
from core.parsing.structure_schema import PageStructure, PlaceRead
from core.parsing.structure_tables import check_table
from core.parsing.structure_types import Checked, Heading, Item, Place, Runs

ABOVE_TOL = 2.0  # points a run may start above its heading and still be under it


def _below(acc: Acc, ids: Sequence[str], parent: str | None, heads: Mapping[str, Heading]) -> bool:
    head = heads.get(parent) if parent else None
    if head is None or head.page != acc.index.page or not head.runs or not ids:
        return True
    first, top = acc.index.run(ids[0]), acc.index.run(head.runs[0])
    return first is None or top is None or first.box.y0 >= top.box.y0 - ABOVE_TOL


def _headings(acc: Acc, read: PageStructure, given: Mapping[str, Heading]) -> dict[str, Heading]:
    page = acc.index.page
    heads = dict(given)
    mine = {g.runs: g.id for g in given.values() if g.page == page}
    alias = {h.id: mine[tuple(h.runs)] for h in read.headings if tuple(h.runs) in mine}
    local = {
        h.id: f"p{page}:{h.id}" for h in read.headings if h.id not in given and h.id not in alias
    }
    for h in read.headings:
        if h.id in given or h.id in alias:
            continue  # the outline's heading (by id or by its runs): the page may not redefine it
        parent = alias.get(h.parent or "", local.get(h.parent or "", h.parent))
        if parent is not None and parent not in heads and parent not in local.values():
            acc.reject(f"heading {h.id}", "unknown parent")
            continue
        if take(acc, f"heading {h.id}", h.runs):
            heads[local[h.id]] = Heading(local[h.id], h.level, parent, page, tuple(h.runs))
    for local_id, outline_id in alias.items():
        heads.setdefault(f"p{page}:{local_id}", heads[outline_id])
    return heads


def _parent(
    read_parent: str | None, heads: Mapping[str, Heading], page: int
) -> tuple[bool, str | None]:
    """(known, document-wide id) of a parent the reader named; known is False for an unknown heading."""
    if read_parent is None:
        return True, None
    for cand in (read_parent, f"p{page}:{read_parent}"):
        if cand in heads:
            return True, heads[
                cand
            ].id  # an alias of an outline heading resolves to the outline's id
    return False, None


def _text_items(acc: Acc, read: PageStructure, heads: Mapping[str, Heading]) -> list[Item]:
    out: list[Item] = []
    blocks = [(f"L{n}", "item", lst.parent, lst.items) for n, lst in enumerate(read.lists, 1)]
    blocks += [(f"P{n}", "paragraph", p.parent, [p.runs]) for n, p in enumerate(read.paragraphs, 1)]
    for block, kind, read_parent, texts in blocks:
        known, parent = _parent(read_parent, heads, acc.index.page)
        if not known:
            acc.reject(block, "unknown parent")
            continue
        for ids in texts:
            if not _below(acc, ids, parent, heads):
                acc.reject(block, "content above its heading")
            elif take(acc, block, ids):
                out.append(Item(kind, block, parent, tuple(ids)))
    return out


def _places(acc: Acc, read: PageStructure, heads: Mapping[str, Heading]) -> list[Place]:
    out = []
    for n, p in enumerate(read.places, 1):
        governs = [g for g in p.governs if acc.index.run(g) is None]
        unknown = [g for g in governs if not _parent(g, heads, acc.index.page)[0]]
        if acc.boxes(p.evidence) is None or not p.evidence or not p.names or unknown:
            acc.reject(f"place {n}", "evidence or target not on the page")
            continue
        out.append(_place(p, heads, acc.index.page))
    return out


def _place(p: PlaceRead, heads: Mapping[str, Heading], page: int) -> Place:
    governs = tuple(_parent(g, heads, page)[1] or g for g in p.governs)
    return Place(tuple(p.names), p.effect, p.scope, p.partial, tuple(p.evidence), governs)


def _key(acc: Acc, read: PageStructure) -> dict[str, Runs]:
    out = {}
    for k in read.key:
        if take(acc, f"key {k.id}", k.label):
            out[k.id] = tuple(k.label)
    return out


def check_structure(index: PageIndex, read: PageStructure, given: Mapping[str, Heading]) -> Checked:
    """What of one reading code can see on the page. `given`: the document outline's headings."""
    acc = Acc(index)
    heads = _headings(acc, read, given)
    key = _key(acc, read)
    tables, items = [], []
    for n, t in enumerate(read.tables, 1):
        got = check_table(acc, f"X{n}", t, key, _parent(t.parent, heads, index.page)[1])
        if got is not None:
            tables.append(got[0])
            items += got[1]
    items += _text_items(acc, read, heads)
    places = _places(acc, read, heads)
    own = tuple(h for h in heads.values() if h.id.startswith(f"p{index.page}:"))
    demoted = _demote(acc, given)
    return Checked(index.page, own, tuple(tables), tuple(items), tuple(places), tuple(acc.rejected),
                   unused_runs(index, acc.used), key=key, demoted=demoted)  # fmt: skip


def _demote(acc: Acc, given: Mapping[str, Heading]) -> tuple[str, ...]:
    """The text-only outline can take a row label for a heading; the page reader, which saw the page,
    wins on its own page: an outline heading whose runs it used as content is no heading."""
    demoted = []
    for g in given.values():
        if g.page != acc.index.page:
            continue
        if acc.used.intersection(g.runs):
            demoted.append(g.id)
            acc.reject(f"outline {g.id}", "the page reader read its runs as content")
        else:
            acc.used.update(g.runs)
    return tuple(demoted)


def unused_runs(index: PageIndex, used: set[str]) -> Runs:
    """Runs of text no kept element uses (a lone symbol is a mark, not text)."""
    return tuple(r.id for r in index.runs if r.id not in used and not _is_symbol(r.text))


def run_text(index: PageIndex, ids: Sequence[str]) -> str:
    """The page's own words for `ids`, in the order given."""
    runs: list[Run | None] = [index.run(i) for i in ids]
    return " ".join(r.text.strip() for r in runs if r is not None)
