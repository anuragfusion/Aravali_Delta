"""Server-rendered HTML -> the same ParsedDocument the PDF parser gives, so the chunker reads both.

stdlib `html.parser`, no JavaScript: a page whose text only a script writes yields nothing, and an
empty document is refused downstream (`no_chunks`), never guessed at. Page furniture (script, style,
nav, header, footer, noscript) is dropped. Each block of text becomes one line on ONE synthetic page,
top to bottom in document order: h1-h6 lines are drawn taller than body lines, so the prose chunker
(a line 1.25x the body height starts a section) keeps a heading with the list under it. A table row is
one line, its cells joined by " | ".
"""

import platform
from html.parser import HTMLParser

from core.models.blocks import BBox, Page, ParsedDocument, Word

PARSER = "html.parser"
MAPPING = "h1"  # bump when the tag-to-line mapping changes; part of the parser version
BODY_H = 10.0
HEADING_H = 15.0  # 1.5x body: over the chunker's 1.25x section threshold
WIDTH = 612.0
_CHAR_W = 5.0
_SKIP = frozenset({"script", "style", "nav", "header", "footer", "noscript", "template", "svg"})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_BLOCKS = _HEADINGS | frozenset({
    "p", "li", "div", "br", "ul", "ol", "dl", "dt", "dd", "section", "article", "main", "aside",
    "table", "tr", "blockquote", "form", "figure", "figcaption", "title", "hr",
})  # fmt: skip
_CELLS = frozenset({"td", "th"})


def is_html(data: bytes | bytearray) -> bool:
    """By content, not by what the server or the registry says it is."""
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith((b"<!doctype html", b"<html"))


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[tuple[str, bool]] = []  # (text, is_heading)
        self.buf: list[str] = []
        self.row: list[str] | None = None  # the cells of the table row being read
        self.skip = 0
        self.heading = 0

    def _flush(self) -> None:
        text = " ".join("".join(self.buf).split())  # inline tags split words: no space added
        self.buf = []
        if not text:
            return
        if self.row is not None:
            self.row.append(text)
        else:
            self.lines.append((text, self.heading > 0))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCKS or tag in _CELLS:
            self._flush()
            self.heading += tag in _HEADINGS
            if tag == "tr":
                self.row = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCKS or tag in _CELLS:
            self._flush()
            self.heading = max(0, self.heading - (tag in _HEADINGS))
            if tag in ("tr", "table") and self.row is not None:
                cells, self.row = self.row, None
                if cells:
                    self.lines.append((" | ".join(cells), False))

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.buf.append(data)


def _page(lines: list[tuple[str, bool]]) -> Page:
    words, y = [], 0.0
    for text, is_heading in lines:
        h = HEADING_H if is_heading else BODY_H
        y += h  # a line's height apart: each block is its own paragraph
        words.append(
            Word(text, BBox(0.0, y, min(WIDTH, len(text) * _CHAR_W), y + h), bold=is_heading)
        )
        y += h
    return Page(1, WIDTH, max(y, BODY_H), tuple(words), ())


def parse_html(data: bytes) -> ParsedDocument:
    # ponytail: utf-8 only, a declared other charset is read with replacement characters
    reader = _Reader()
    reader.feed(data.decode("utf-8", errors="replace"))
    reader.close()
    reader._flush()
    major, minor = platform.python_version_tuple()[:2]  # html.parser changes by minor, not by patch
    version = f"{major}.{minor}+{MAPPING}"
    return ParsedDocument((_page(reader.lines),), PARSER, version)
