"""Analysis -> IncomingChunks for the delta engine (Phase B).

Table rows are one chunk per row, each carrying one statement per populated cell (docs/04: a row
chunk carries the header and caption; PLAN C: a statement per populated cell). `stable_path` has
NO ordinals: a row is keyed by its own label, so inserting a row does not re-hash the rest. A
repeated key gets an occurrence counter in `slot_key` only.
"""

import re
from collections import Counter
from dataclasses import dataclass, replace

from core.chunking.document import Analysis
from core.chunking.split import split_prose
from core.chunking.tokens import count_tokens
from core.hashing.hashes import chunk_hash
from core.hashing.normalise import normalise
from core.models.appetite import Cell
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.ingest import IncomingChunk
from core.models.tables import ClassList, Matrix, Statement

_SLUG = re.compile(r"[^a-z0-9]+")
_CONTINUED = re.compile(r"\s*\((continued|cont\.?)\)\s*$", re.I)
_BODY = 1.25  # a line this much taller than the body text starts a new section


@dataclass(frozen=True)
class ChunkConfig:
    authority_type: str  # the caller says whose content this is; the parser never decides it
    chunk_tokens: int = 512
    overlap: int = 64


def _section(caption: str) -> str:
    """The table's name for identity: "(continued)" says which page a row landed on, and a row that
    moves between pages must keep its key."""
    return _CONTINUED.sub("", caption).strip() or "Table"


def _slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")[:80] or "unlabelled"


def _chunk(
    where: tuple[str, str, str], text: str, kind: str, cfg: ChunkConfig, reason: str | None = None
) -> IncomingChunk:
    """`where` is (stable_path, slot_key, display_path). A `reason` quarantines the chunk."""
    path, slot, display = where
    body = normalise(text)
    return IncomingChunk(
        chunk_hash(body, path),
        slot,
        path,
        display,
        0,
        body,
        count_tokens(body),
        kind,
        cfg.authority_type,
        is_quarantined=reason is not None,
        quarantine_reason=reason,
    )


def _quarantined_table(m: Matrix, cfg: ChunkConfig, seen: Counter[str]) -> IncomingChunk:
    codes = sorted({f.code for f in m.findings if f.severity == "error"})
    path = f"{_section(m.caption)} > Unreadable table p{m.page}"
    seen[path] += 1
    text = f"A table on page {m.page} could not be read reliably ({', '.join(codes)}). No appetite is stated by this entry."
    reason = "unreadable_table: " + ", ".join(codes)
    return _chunk((path, f"{path}|{seen[path]}", path), text, "table_block", cfg, reason)


def _block(m: Matrix, cfg: ChunkConfig, seen: Counter[str]) -> IncomingChunk:
    path = f"{_section(m.caption)} > Table"
    seen[path + "|block"] += 1
    rows = "; ".join(r.label for r in m.rows)
    text = f"{m.caption or 'Table'} (page {m.page}). Columns: {'; '.join(m.columns)}. Rows: {rows}."
    where = (path, f"{path}|block|{seen[path + '|block']}", f"{path} p{m.page}")
    return _chunk(where, text, "table_block", cfg)


def table_chunks(
    m: Matrix, stmts: tuple[Statement, ...], cfg: ChunkConfig, seen: Counter[str]
) -> list[IncomingChunk]:
    if m.is_quarantined:
        return [replace(_quarantined_table(m, cfg, seen), page_start=m.page)]
    out = [_block(m, cfg, seen)]
    by_row: dict[int, list[Statement]] = {}
    for s in stmts:
        by_row.setdefault(s.row, []).append(s)
    for r, row_stmts in sorted(by_row.items()):
        label = m.rows[r].label
        path = f"{_section(m.caption)} > Table > key:{_slug(label)}"
        seen[path] += 1
        display = f"{m.caption or 'Table'} > p{m.page} > row {r + 1}: {label}"
        notes = [f"Table note: {f}" for f in m.footnotes]  # once per row chunk, not per cell
        text = "\n".join([*(s.text for s in row_stmts), *notes])
        row = _chunk((path, f"{path}|{seen[path]}", display), text, "table_row", cfg)
        cells = tuple(
            Cell(s.row_label, s.column_label, s.meaning, s.text, s.page, s.modifiers)
            for s in row_stmts
        )
        out.append(replace(row, cells=cells))
    return [replace(c, page_start=m.page) for c in out]


@dataclass
class _Line:
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in sorted(self.words, key=lambda w: w.box.x0))

    @property
    def top(self) -> float:
        return min(w.box.y0 for w in self.words)

    @property
    def height(self) -> float:
        return max(w.box.h for w in self.words)


def _lines(words: list[Word]) -> list[_Line]:
    out: list[_Line] = []
    for w in sorted(words, key=lambda w: (w.box.cy, w.box.x0)):
        if out and abs(out[-1].words[0].box.cy - w.box.cy) <= 3.0:
            out[-1].words.append(w)
        else:
            out.append(_Line([w]))
    return out


def _split_heading(ln: _Line, body: float) -> tuple[str, list[str]]:
    """A heading line can carry the first item beside it (a label column and a value column on one
    baseline): the heading is the words in the heading's size, the rest is the text's first line."""
    tall = [w for w in ln.words if w.box.h >= _BODY * body]
    rest = [w for w in ln.words if w.box.h < _BODY * body]
    return _Line(tall).text, [_Line(rest).text] if rest else []


def _leftover(page: Page, boxes: list[BBox], skip: frozenset[str]) -> list[Word]:
    return [
        w
        for w in page.words
        if w.rotation == 0.0
        and w.text.strip() not in skip
        and not any(b.x0 <= w.box.cx <= b.x1 and b.y0 <= w.box.cy <= b.y1 for b in boxes)
    ]


def prose_chunks(
    doc: ParsedDocument, a: Analysis, cfg: ChunkConfig, skip: frozenset[str], seen: Counter[str]
) -> list[IncomingChunk]:
    """Text outside every table, as paragraphs under the heading above them."""
    out: list[IncomingChunk] = []
    heading, paras = "Document", []  # type: str, list[str]
    start = 1  # the page the current heading's text began on (the citation page)
    joinable = False  # no text since the last heading line: the next heading line joins it (F3a)
    for page in doc.pages:
        if paras:  # a chunk never spans a page break, so the page it is cited to is exact
            out += _flush(heading, paras, cfg, seen, start)
            paras = []
        boxes = _boxes(a, page.number)
        lines = _lines(_leftover(page, boxes, skip))
        if not lines:
            continue
        body = sorted(ln.height for ln in lines)[len(lines) // 2]
        prev_bottom = lines[0].top
        for ln in lines:
            if ln.height >= _BODY * body and len(ln.text) < 120:
                head, rest = _split_heading(ln, body)
                if joinable:  # stacked heading lines are one heading; the one above is kept
                    heading = f"{heading} {head}"
                else:
                    out += _flush(heading, paras, cfg, seen, start)
                    heading = head
                paras, start, joinable = rest, page.number, not rest
            elif paras and ln.top - prev_bottom <= 0.6 * ln.height:
                paras[-1] += " " + ln.text
            else:
                if not paras:
                    start = page.number
                paras.append(ln.text)
                joinable = False
            prev_bottom = ln.top + ln.height
    out += _flush(heading, paras, cfg, seen, start)
    return out + _repeated(doc, a, cfg, skip, seen)


def _boxes(a: Analysis, page_no: int) -> list[BBox]:
    """Where tables and their legends sit: text inside is accounted for by them, not by prose."""
    listed = list(a.class_list.consumed) if a.class_list and a.class_list.page == page_no else []
    return (
        [m.box for m in a.matrices if m.page == page_no]
        + [b for m in a.matrices if m.page == page_no and m.legend for b in m.legend.text_boxes]
        + listed
    )


# VERIFY: every line repeated on 40%+ of pages is kept once as one chunk, however much is furniture (docs/verify.md)
def _repeated(
    doc: ParsedDocument, a: Analysis, cfg: ChunkConfig, skip: frozenset[str], seen: Counter[str]
) -> list[IncomingChunk]:
    """Text that repeats on enough pages to count as page furniture is left out of every page's
    prose, but it is not worthless: biBERK repeats "BOP Available: <29 states>" in its header and
    AmTrust repeats "This is a small sample of total classes". Each distinct line is kept ONCE, cited
    to the first page it appeared on."""
    lines: dict[str, int] = {}
    for page in doc.pages:
        boxes = _boxes(a, page.number)
        furniture = [
            w
            for w in page.words
            if w.rotation == 0.0
            and w.text.strip() in skip
            and not any(b.x0 <= w.box.cx <= b.x1 and b.y0 <= w.box.cy <= b.y1 for b in boxes)
        ]
        for ln in _lines(furniture):
            lines.setdefault(ln.text, page.number)
    if not lines:
        return []
    return _flush("Repeated page text", list(lines), cfg, seen, min(lines.values()))


def _flush(
    heading: str, paras: list[str], cfg: ChunkConfig, seen: Counter[str], page: int
) -> list[IncomingChunk]:
    out = []
    for text in split_prose(paras, cfg.chunk_tokens, cfg.overlap):
        path = f"{heading} > Text"
        seen[path] += 1
        chunk = _chunk((path, f"{path}|{seen[path]}", heading), text, "prose", cfg)
        out.append(replace(chunk, page_start=page))
    return out


def class_list_chunks(cl: ClassList, cfg: ChunkConfig, seen: Counter[str]) -> list[IncomingChunk]:
    """One row chunk per class, one cell per line the scope sentence names (ADR 0041). The condition
    rides on the cells, never in the text: "vary by state" in the text would read as a state hedge."""
    out = []
    for item in cl.items:
        path = f"Class list > key:{_slug(item.label)}"
        seen[path] += 1
        printed = item.printed or item.label  # the text keeps the page's words: it is the evidence
        lines = [f"{printed} | {lob}: {cl.claim}" for lob in cl.lob_labels]
        where = (path, f"{path}|{seen[path]}", f"Class list > p{cl.page}: {printed}")
        row = _chunk(where, "\n".join(lines), "table_row", cfg)
        cells = tuple(
            Cell(
                item.label,
                lob,
                cl.claim,
                line,
                cl.page,
                (),
                cl.condition,
                item.restriction,
                item.printed,
            )
            for lob, line in zip(cl.lob_labels, lines, strict=True)
        )
        out.append(replace(row, cells=cells, page_start=cl.page))
    return out


def chunk_document(
    doc: ParsedDocument, a: Analysis, cfg: ChunkConfig, boilerplate: frozenset[str] = frozenset()
) -> list[IncomingChunk]:
    seen: Counter[str] = Counter()
    chunks: list[IncomingChunk] = []
    for m, stmts in a.statements:
        chunks += table_chunks(m, stmts, cfg, seen)
    if a.class_list is not None:
        chunks += class_list_chunks(a.class_list, cfg, seen)
    return chunks + prose_chunks(doc, a, cfg, boilerplate, seen)
