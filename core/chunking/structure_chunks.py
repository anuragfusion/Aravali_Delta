"""PROTOTYPE (combined reading trial, plan 2026-12-13): chunks from a checked structure. Pure: no IO, no model.

Every word of a chunk is a LiteParse run of the page; the model chose only where runs go. Structure words
are code's: the path (the heading chain), " | " between a row's values, and a scale's "step k of n".
A table row is one chunk, each value named by its column header (or its step on the header's scale); a
list is one chunk, split under `max_tokens`; a paragraph is one chunk; runs no reader placed become
plain text chunks in reading order, so nothing on the page is lost."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.chunking.tokens import count_tokens
from core.parsing.outline import Outline
from core.parsing.page_index import PageIndex
from core.parsing.structure_check import run_text
from core.parsing.structure_types import Checked, Heading, Item, Runs, Table

MAX_TOKENS = 350
UNPLACED = "Text not placed"


@dataclass(frozen=True)
class ReadChunk:
    page: int
    path: tuple[str, ...]
    text: str
    kind: str  # row | list | paragraph | unplaced
    block: str
    runs: Runs
    heading: str | None


def _heads(outline: Outline, checked: Mapping[int, Checked]) -> dict[str, Heading]:
    """Every heading of the document, an outline heading a page reader demoted bypassed (its children
    hang from its parent)."""
    demoted = {d for c in checked.values() for d in c.demoted}
    out = {h.id: h for h in outline.headings}
    for c in checked.values():
        out.update({h.id: h for h in c.headings})

    def lift(parent: str | None) -> str | None:
        while parent in demoted and parent in out:
            parent = out[parent].parent
        return parent

    return {  # a demoted heading keeps its place in the chain but prints nothing
        hid: Heading(h.id, h.level, lift(h.parent), h.page, () if hid in demoted else h.runs)
        for hid, h in out.items()
    }  # fmt: skip


def _path(
    hid: str | None, heads: Mapping[str, Heading], pages: Mapping[int, PageIndex]
) -> list[str]:
    chain: list[str] = []
    seen: set[str] = set()
    while hid is not None and hid in heads and hid not in seen:
        seen.add(hid)
        h = heads[hid]
        chain.append(run_text(pages[h.page], h.runs) if h.page in pages else "")
        hid = h.parent
    return [t for t in reversed(chain) if t]


def _column(index: PageIndex, table: Table, j: int) -> str:
    step = table.scale.step(j) if table.scale else None
    if step is not None and table.scale is not None:
        ends = f"{run_text(index, table.scale.start)} → {run_text(index, table.scale.end)}"
        return f"{ends}, step {step[0]} of {step[1]}"
    head = table.headers[j] if j < len(table.headers) else ()
    return run_text(index, head) if head else f"column {j + 1}"


def _row(index: PageIndex, item: Item, table: Table) -> tuple[str, Runs]:
    parts, runs = [run_text(index, item.runs)], [*item.runs]
    for c in item.cells:
        value = "; ".join(v for v in (run_text(index, c.runs), run_text(index, c.key or ())) if v)
        parts.append(f"{_column(index, table, c.column)}: {value}")
        runs += [*c.runs, *(c.key or ())]
    return " | ".join(parts), tuple(runs)


def _split(lines: Sequence[tuple[str, Runs]], max_tokens: int) -> list[tuple[str, Runs]]:
    out: list[tuple[str, Runs]] = []
    text: list[str] = []
    runs: list[str] = []
    for line, ids in lines:
        if text and count_tokens("\n".join([*text, line])) > max_tokens:
            out.append(("\n".join(text), tuple(runs)))
            text, runs = [], []
        text.append(line)
        runs += ids
    if text:
        out.append(("\n".join(text), tuple(runs)))
    return out


def _page_chunks(index: PageIndex, c: Checked, heads: Mapping[str, Heading], pages: Mapping[int, PageIndex],
                 max_tokens: int) -> list[ReadChunk]:  # fmt: skip
    tables = {t.id: t for t in c.tables}
    out: list[ReadChunk] = []
    groups: dict[tuple[str, str | None], list[tuple[str, Runs]]] = {}
    for it in c.items:
        if it.kind == "row" and it.block in tables:
            text, runs = _row(index, it, tables[it.block])
            path = [*_path(it.parent, heads, pages), *(run_text(index, g) for g in it.groups)]
            title = tables[it.block].title
            path += [run_text(index, title)] if title else []
            out.append(ReadChunk(c.page, tuple(path), text, "row", it.block, runs, it.parent))
        else:
            groups.setdefault((it.block, it.parent), []).append((run_text(index, it.runs), it.runs))
    for (block, parent), lines in groups.items():
        kind = "list" if block.startswith("L") else "paragraph"
        for text, runs in _split(lines, max_tokens):
            out.append(
                ReadChunk(
                    c.page, tuple(_path(parent, heads, pages)), text, kind, block, runs, parent
                )
            )
    return out


def _unplaced(index: PageIndex, ids: Runs, max_tokens: int) -> list[ReadChunk]:
    lines: list[tuple[str, Runs]] = []
    for rid in ids:
        run = index.run(rid)
        if run is None:
            continue
        lines.append((run.text.strip(), (rid,)))
    return [
        ReadChunk(index.page, (UNPLACED,), t, "unplaced", "U", r, None)
        for t, r in _split(lines, max_tokens)
    ]


def chunks_from_structure(
    pages: Mapping[int, PageIndex],
    outline: Outline,
    checked: Mapping[int, Checked],
    max_tokens: int = MAX_TOKENS,
) -> list[ReadChunk]:
    """Every page's checked structure as chunks, then its unplaced runs, page by page."""
    heads = _heads(outline, checked)
    out: list[ReadChunk] = []
    for n in sorted(checked):
        if n not in pages:
            continue
        out += _page_chunks(pages[n], checked[n], heads, pages, max_tokens)
        out += _unplaced(pages[n], checked[n].unused, max_tokens)
    return out
