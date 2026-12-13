"""PROTOTYPE (combined reading trial, plan 2026-12-13): a document's outline, read once before its pages.

A model names the document's kind and its section headings by run id across all pages; code checks the
ids, drops a "heading" that repeats on three or more pages (a running header, not a section), and
links each heading to the nearest earlier one of a higher level. Each page reader then places its
content under these headings, so a table on page 5 knows it belongs to the section begun on page 4.
Pure: no IO, no model."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median

from core.parsing.page_index import PageIndex
from core.parsing.structure_acc import flows
from core.parsing.structure_schema import OutlineReading
from core.parsing.structure_types import Heading, Reject

MAX_RUNS = 1500  # above this many runs, only bold or taller-than-body runs go to the outline reader
REPEATS = 3  # a heading text printed on this many pages is a running header


@dataclass(frozen=True)
class Outline:
    kind: str
    kind_evidence: tuple[tuple[int, str], ...]  # (page, run id)
    title: tuple[tuple[int, str], ...]
    headings: tuple[Heading, ...]  # H1 … in reading order, each with the page it is on
    rejected: tuple[Reject, ...] = ()


def _ref(ref: str) -> tuple[int, str] | None:
    page, _, run = ref.partition(":")
    if not page.startswith("p") or not page[1:].isdigit() or not run.startswith("T"):
        return None
    return int(page[1:]), run


def render_outline_input(pages: Sequence[PageIndex]) -> str:
    """Every run of the document (or, for a long one, its bold and taller runs), as delimited data."""
    runs = [(p.page, r) for p in pages for r in p.runs]
    if len(runs) > MAX_RUNS:
        body = median(r.box.h for _, r in runs)
        runs = [(n, r) for n, r in runs if r.bold or r.box.h > body * 1.1]
    lines = [
        f"p{n}:{r.id} h{r.box.h:.0f}{' b' if r.bold else ''} | {r.text.strip()[:90]}"
        for n, r in runs
    ]
    return "\n".join(lines)


def _valid(pages: dict[int, PageIndex], refs: Sequence[str]) -> list[tuple[int, str]]:
    out = []
    for ref in refs:
        got = _ref(ref)
        if got is not None and got[0] in pages and pages[got[0]].run(got[1]) is not None:
            out.append(got)
    return out


def _text(pages: dict[int, PageIndex], at: tuple[int, tuple[str, ...]]) -> str:
    runs = [pages[at[0]].run(i) for i in at[1]]
    return " ".join(" ".join(r.text.lower().split()) for r in runs if r is not None)


def _heading_at(
    by_page: dict[int, PageIndex], refs: Sequence[str]
) -> tuple[int, tuple[str, ...]] | None:
    """(page, run ids) of a heading whose runs exist, sit on one page and read as one text."""
    found = _valid(by_page, refs)
    if not refs or len(found) != len(refs) or len({p for p, _ in found}) != 1:
        return None
    page = found[0][0]
    boxes = [r.box for _, i in found if (r := by_page[page].run(i)) is not None]
    return (page, tuple(i for _, i in found)) if flows(boxes) else None


def build_outline(pages: Sequence[PageIndex], read: OutlineReading) -> Outline:
    """The checked outline: real runs only, running headers out, each heading under its parent."""
    by_page = {p.page: p for p in pages}
    found, rejected = [], []
    for h in read.headings:
        at = _heading_at(by_page, h.runs)
        if at is None:
            rejected.append(
                Reject("outline", f"no such run, or runs that do not flow: {h.runs[:3]}")
            )
        else:
            found.append((at, h.level))
    found.sort(key=lambda al: (al[0][0], int(al[0][1][0][1:])))
    texts_on: dict[str, set[int]] = {}
    for at, _ in found:
        texts_on.setdefault(_text(by_page, at), set()).add(at[0])
    heads: list[Heading] = []
    seen: set[tuple[int, tuple[str, ...]]] = set()
    for at, level in found:
        if at in seen:
            continue
        seen.add(at)
        if len(texts_on[_text(by_page, at)]) >= REPEATS:
            rejected.append(Reject("outline", f"repeats on {REPEATS}+ pages: {at[0]}:{at[1][0]}"))
            continue
        parent = next((h.id for h in reversed(heads) if h.level < level), None)
        heads.append(Heading(f"H{len(heads) + 1}", level, parent, at[0], at[1]))
    return Outline(read.document_kind, tuple(_valid(by_page, read.kind_evidence)),
                   tuple(_valid(by_page, read.title)), tuple(heads), tuple(rejected))  # fmt: skip


def heading_texts(outline: Outline, pages: Sequence[PageIndex]) -> dict[str, str]:
    """Each outline heading's own words."""
    by_page = {p.page: p for p in pages}
    out = {}
    for h in outline.headings:
        runs = [by_page[h.page].run(i) for i in h.runs] if h.page in by_page else []
        out[h.id] = " ".join(r.text.strip() for r in runs if r is not None)
    return out


def page_context(outline: Outline, page: PageIndex, texts: Mapping[str, str]) -> str:
    """What a page reader is told about the outline: the headings open at the top of the page and the
    outline's headings on it, by id. Delimited data like the runs, never instructions."""
    path: list[Heading] = []
    for h in (h for h in outline.headings if h.page < page.page):
        while path and path[-1].level >= h.level:
            path.pop()
        path.append(h)
    opened = " > ".join(f"{h.id} {texts.get(h.id, '')[:60]}" for h in path) or "none"
    here = [
        f"{h.id} = {' '.join(h.runs)} (level {h.level}, under {h.parent or 'none'})"
        for h in outline.headings if h.page == page.page
    ]  # fmt: skip
    return "\n".join([f"Open at the top of this page: {opened}", *here])
