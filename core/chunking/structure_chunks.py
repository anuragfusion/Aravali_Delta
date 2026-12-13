"""Chunks from a model's checked reading of a page (ADR 0056). Pure: no IO, no model.

Every word of a chunk is a LiteParse run of the page; the model chose only where runs go. Structure words
are code's: the path (the heading chain), " | " between a row's values, and a scale's "step k of n".
A table row is one chunk, each value named by its column header (or its step on the header's scale); a
list is one chunk, split under `max_tokens`; a paragraph is one chunk; runs no reader placed become
plain text chunks in reading order, so nothing on the page is lost."""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.chunking.tokens import count_tokens
from core.hashing.hashes import chunk_hash
from core.hashing.normalise import normalise
from core.models.ingest import IncomingChunk
from core.parsing.outline import Outline
from core.parsing.page_index import PageIndex
from core.parsing.readings import Readings
from core.parsing.structure_check import check_structure, run_text
from core.parsing.structure_schema import PageStructure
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


# ---- reading chunks for the delta engine (ADR 0056) ------------------------------------------------
_SLUG = re.compile(r"[^a-z0-9]+")
# The reading chunks' format, carried into the parser version with the reader version (ADR 0056 decision 6):
# f1 stable path "Model reading › … › kind:first line"; f2 the heading path alone.
READING_FORMAT = "f2"
_KIND = {"row": "table_row", "list": "list"}  # paragraphs and unplaced runs are prose


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")[:80] or "unlabelled"


def _better(
    index: PageIndex, reads: Sequence[PageStructure], given: Mapping[str, Heading]
) -> Checked | None:
    """The read whose checked structure keeps the most; the earlier read wins a tie (never timing)."""
    checked = [check_structure(index, r, given) for r in reads]
    return max(checked, key=lambda c: len(c.items)) if checked else None


def _incoming(
    rc: ReadChunk, version: str, authority: str, seen: Counter[str]
) -> IncomingChunk | None:
    body = normalise(rc.text)
    if not body:
        return None
    first = rc.text.split("\n")[0].split(" | ")[0]
    # The heading path alone, as rule chunks have: it is what the chunk is embedded and indexed under,
    # and "Model reading › … › kind:first line" there cost 1 to 3 points of Recall@5 (measured 2026-12-13).
    stable = " > ".join(rc.path) or "Page"
    # identity lives in the slot: no ordinals; the slug is cut short, so repeats of the slot are counted
    base = f"reading|{_slug(f'{stable} {rc.kind} {first}')}"
    seen[base] += 1
    slot = base + (f"|{seen[base]}" if seen[base] > 1 else "")
    display = f"Model reading p{rc.page} › " + (" › ".join(rc.path) or "Page")
    return IncomingChunk(chunk_hash(body, stable), slot, stable, display, 0, body, count_tokens(body),
                         _KIND.get(rc.kind, "prose"), authority, page_start=rc.page,
                         reader_version=version)  # fmt: skip


def reading_chunks(readings: Readings, authority: str) -> list[IncomingChunk]:
    """Every read page's checked structure as chunks for the delta engine, beside the rule chunks."""
    given = {h.id: h for h in readings.outline.headings}
    checked = {
        p: c for p, reads in sorted(readings.pages.items())
        if p in readings.indexes and (c := _better(readings.indexes[p], reads, given)) is not None
    }  # fmt: skip
    seen: Counter[str] = Counter()
    out = (_incoming(rc, readings.version, authority, seen)
           for rc in chunks_from_structure(readings.indexes, readings.outline, checked))  # fmt: skip
    return [c for c in out if c is not None]
