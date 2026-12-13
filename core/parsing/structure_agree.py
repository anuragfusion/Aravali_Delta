"""PROTOTYPE (combined reading trial, plan 2026-12-13): keep only what two independent readers placed alike.

Both readings point at the same runs, so agreement is exact: an item is kept when the other reader has
the same runs under the same parent (a page heading is compared by its runs, an outline heading by its
id); a row keeps the cells both read alike; a scale is kept when both read the same scale. Runs that
lose their place go back to `unused`, where the paragraph chunker picks them up. Pure."""

from collections.abc import Hashable, Iterable

from core.parsing.structure_types import Checked, Heading, Item, Place, Reject, Table


def _pkey(parent: str | None, heads: dict[str, Heading]) -> Hashable:
    if parent is None or parent.startswith("H"):
        return parent  # none, or the shared outline's heading
    h = heads.get(parent)
    return ("runs", h.runs) if h is not None else parent


def _ikey(item: Item, heads: dict[str, Heading]) -> Hashable:
    return item.kind, item.runs, item.groups, _pkey(item.parent, heads)


def _pl(p: Place) -> Hashable:
    names = frozenset(n.strip().lower() for n in p.names)
    return names, p.effect, p.scope, (p.partial or "").strip().lower()


def _used(
    c: Checked, tables: Iterable[Table] | None = None, items: Iterable[Item] | None = None
) -> set[str]:
    out: set[str] = {i for h in c.headings for i in h.runs}
    for t in c.tables if tables is None else tables:
        out.update(t.title, *t.headers)
    for it in c.items if items is None else items:
        out.update(
            it.runs,
            *it.groups,
            *(cell.runs for cell in it.cells),
            *(cell.key or () for cell in it.cells),
        )
    return out


def _rows(first: Item, second: Item | None) -> Item | None:
    if second is None:
        return None
    other = {(c.column, c.runs, c.key) for c in second.cells}
    cells = tuple(c for c in first.cells if (c.column, c.runs, c.key) in other)
    return Item(first.kind, first.block, first.parent, first.runs, first.groups, cells)


def _scales(first: Checked, second: Checked, kept: list[Item]) -> list[Table]:
    def scale_of(c: Checked, block: str) -> Hashable:
        t = next((t for t in c.tables if t.id == block), None)
        return (
            None
            if t is None or t.scale is None
            else (t.scale.start, t.scale.end, t.scale.first, t.scale.last)
        )

    second_block = {it.runs: it.block for it in second.items if it.kind == "row"}
    out = []
    for t in first.tables:
        rows = [it for it in kept if it.block == t.id]
        if not rows:
            continue
        agreed = scale_of(first, t.id) == scale_of(second, second_block.get(rows[0].runs, ""))
        out.append(t if agreed else Table(t.id, t.parent, t.title, t.headers, None))
    return out


def agree(first: Checked, second: Checked) -> Checked:
    """`first`'s reading, cut down to what `second` read the same way."""
    h1, h2 = {h.id: h for h in first.headings}, {h.id: h for h in second.headings}
    head_runs = {h.runs for h in second.headings}
    headings = tuple(h for h in first.headings if h.runs in head_runs)
    others = {_ikey(it, h2): it for it in second.items}
    items = []
    for it in first.items:
        twin = others.get(_ikey(it, h1))
        got = _rows(it, twin) if it.kind == "row" else (it if twin is not None else None)
        if got is not None:
            items.append(got)
    tables = _scales(first, second, items)
    places = tuple(p for p in first.places if _pl(p) in {_pl(q) for q in second.places})
    demoted = tuple(sorted(set(first.demoted) | set(second.demoted)))
    kept = Checked(first.page, headings, tuple(tables), tuple(items), places, (), (), key=first.key)
    lost = _used(first) - _used(kept)
    unused = tuple(sorted(set(first.unused) | lost, key=lambda i: int(i[1:])))
    note = Reject(
        "agree", f"{len(first.items) - len(items)} of {len(first.items)} items read differently"
    )
    return Checked(first.page, headings, tuple(tables), tuple(items), places,
                   (*first.rejected, *second.rejected, note), unused, key=first.key,
                   demoted=demoted)  # fmt: skip
