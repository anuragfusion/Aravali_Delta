"""A parsed document -> IncomingChunks for the delta engine (Phase B).

Every page's text is prose, paragraphs under the heading above them. Tables and class lists are read
by the page reader (ADR 0052, 0053, 0058), which adds its own section chunks; the pattern readers that
used to cut table and class-list chunks here are gone (ADR 0056).
"""

import re
from collections import Counter
from dataclasses import dataclass, replace

from core.chunking.split import split_prose
from core.chunking.tokens import count_tokens
from core.hashing.hashes import chunk_hash
from core.hashing.normalise import normalise
from core.models.blocks import Page, ParsedDocument, Word
from core.models.ingest import IncomingChunk

_SLUG = re.compile(r"[^a-z0-9]+")
_BODY = 1.25  # a line this much taller than the body text starts a new section


@dataclass(frozen=True)
class ChunkConfig:
    authority_type: str  # the caller says whose content this is; the parser never decides it
    chunk_tokens: int = 512
    overlap: int = 64


def _slug(text: str) -> str:
    """A stable key part (the reader's section chunks use it: a key never changes its hash)."""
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


BOILERPLATE_SHARE = 0.4  # text on at least this share of pages (and 3+) is page furniture


def boilerplate(doc: ParsedDocument) -> frozenset[str]:
    seen: Counter[str] = Counter()
    for page in doc.pages:
        seen.update({w.text.strip() for w in page.words})
    floor = max(3, int(BOILERPLATE_SHARE * len(doc.pages)))
    return frozenset(t for t, n in seen.items() if n >= floor)


def _leftover(page: Page, skip: frozenset[str]) -> list[Word]:
    return [w for w in page.words if w.rotation == 0.0 and w.text.strip() not in skip]


def prose_chunks(
    doc: ParsedDocument, cfg: ChunkConfig, skip: frozenset[str], seen: Counter[str]
) -> list[IncomingChunk]:
    """A page's text, as paragraphs under the heading above them."""
    out: list[IncomingChunk] = []
    heading, paras = "Document", []  # type: str, list[str]
    start = 1  # the page the current heading's text began on (the citation page)
    for page in doc.pages:
        if paras:  # a chunk never spans a page break, so the page it is cited to is exact
            out += _flush(heading, paras, cfg, seen, start)
            paras = []
        lines = _lines(_leftover(page, skip))
        if not lines:
            continue
        body = sorted(ln.height for ln in lines)[len(lines) // 2]
        prev_bottom = lines[0].top
        for ln in lines:
            if ln.height >= _BODY * body and len(ln.text) < 120:
                out += _flush(heading, paras, cfg, seen, start)
                heading, rest = _split_heading(ln, body)
                paras, start = rest, page.number
            elif paras and ln.top - prev_bottom <= 0.6 * ln.height:
                paras[-1] += " " + ln.text
            else:
                if not paras:
                    start = page.number
                paras.append(ln.text)
            prev_bottom = ln.top + ln.height
    out += _flush(heading, paras, cfg, seen, start)
    return out + _repeated(doc, cfg, skip, seen)


# VERIFY: every line repeated on 40%+ of pages is kept once as one chunk, however much is furniture (docs/verify.md)
def _repeated(
    doc: ParsedDocument, cfg: ChunkConfig, skip: frozenset[str], seen: Counter[str]
) -> list[IncomingChunk]:
    """Text that repeats on enough pages to count as page furniture is left out of every page's
    prose, but it is not worthless: biBERK repeats "BOP Available: <29 states>" in its header and
    AmTrust repeats "This is a small sample of total classes". Each distinct line is kept ONCE, cited
    to the first page it appeared on."""
    lines: dict[str, int] = {}
    for page in doc.pages:
        furniture = [w for w in page.words if w.rotation == 0.0 and w.text.strip() in skip]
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


def chunk_document(
    doc: ParsedDocument, cfg: ChunkConfig, boilerplate: frozenset[str] = frozenset()
) -> list[IncomingChunk]:
    return prose_chunks(doc, cfg, boilerplate, Counter())
