"""Digital PDF -> ParsedDocument, through LiteParse (Apache-2.0, local, ADR 0015).

Only this module imports the parser, so it can be replaced. We take LiteParse's raw text items and
vector shapes, NOT its Markdown: on a symbol-coded table the Markdown drops the icons and runs the
rows together. OCR is off: this is for digital PDFs, and a page with no text is a finding, not a
guess (see checks.py).
"""

import bisect
import importlib.metadata
import tempfile
import threading
from dataclasses import replace
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from liteparse import LiteParse

from core.chunking.spacing import respace
from core.models.blocks import BBox, Glyph, Line, Page, ParsedDocument, Shape, Word

PARSER = "liteparse"
SPACING = "s1"  # word gaps from glyph advances (ADR 0042); part of the parser version
_BOLD_WEIGHT = 600
_PDFIUM = threading.Lock()  # ponytail: PDFium is not thread-safe and ingest parses in threads


def _hex(color: str | None) -> str | None:
    """LiteParse gives 'aarrggbb'. A fully transparent colour is no colour."""
    if not color or len(color) not in (6, 8):
        return None
    if len(color) == 8:
        if color[:2] == "00":
            return None
        color = color[2:]
    return color.lower()


def _rotation(raw: float | None) -> float:
    deg = ((raw or 0.0) + 180.0) % 360.0 - 180.0
    return 0.0 if abs(deg) < 0.5 else deg


def _word(it: Any) -> Word:
    weight = getattr(it, "font_weight", None) or 0
    bold = weight >= _BOLD_WEIGHT or "bold" in str(it.font_name or "").lower()
    box = BBox(it.x, it.y, it.x + it.width, it.y + it.height)
    return Word(
        it.text,
        box,
        _rotation(getattr(it, "rotation", 0.0)),
        bold,
        _hex(getattr(it, "fill_color", None)),
        str(it.font_name) if getattr(it, "font_name", None) else None,
    )


def _shape(s: Any) -> Shape:
    x, y, w, h = s.bbox  # LiteParse reports (x, y, width, height)
    return Shape(
        BBox(x, y, x + w, y + h),
        _hex(s.fill_color) if s.fill else None,
        _hex(s.stroke_color) if s.stroke else None,
    )


def _glyphs(data: bytes) -> dict[int, list[Glyph]]:
    """Every page's characters with their advance boxes, top-left origin like LiteParse, by x."""
    out: dict[int, list[Glyph]] = {}
    with _PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            for i in range(len(pdf)):
                page = pdf[i]
                height, text = page.get_height(), page.get_textpage()
                found = []
                for k in range(text.count_chars()):
                    left, bottom, right, top = text.get_charbox(k, loose=True)
                    ch = text.get_text_range(k, 1)
                    found.append(Glyph(ch, BBox(left, height - top, right, height - bottom)))
                out[i + 1] = sorted(found, key=lambda g: g.box.cx)
        finally:
            pdf.close()
    return out


def _within(box: BBox, glyphs: list[Glyph], keys: list[float]) -> list[Glyph]:
    """The glyphs whose centre lies inside the item's box, left to right."""
    lo, hi = bisect.bisect_left(keys, box.x0), bisect.bisect_right(keys, box.x1)
    return [g for g in glyphs[lo:hi] if box.y0 <= g.box.cy <= box.y1]


def _respaced(word: Word, glyphs: list[Glyph], keys: list[float]) -> Word:
    if word.rotation != 0.0:
        return word
    text = respace(word.text, _within(word.box, glyphs, keys))
    return word if text == word.text else replace(word, text=text)  # every other field kept


def _page(pg: Any, glyphs: list[Glyph]) -> Page:
    vg = pg.vector_graphics
    shapes = tuple(_shape(s) for s in vg.shapes) if vg else ()
    lines = tuple(Line(ln.x1, ln.y1, ln.x2, ln.y2) for ln in vg.lines) if vg else ()
    keys = [g.box.cx for g in glyphs]
    words = tuple(_respaced(_word(it), glyphs, keys) for it in pg.text_items if it.text.strip())
    return Page(pg.page_num, pg.width, pg.height, words, shapes, lines)


def parse_pdf(data: bytes, target_pages: str | None = None) -> ParsedDocument:
    parser = LiteParse(
        ocr_enabled=False,
        output_format="json",
        extract_vector_graphics=True,
        extract_text_metadata=True,
        target_pages=target_pages,
        quiet=True,
    )
    result = parser.parse(data)
    glyphs = _glyphs(data)
    version = f"{importlib.metadata.version('liteparse')}+{SPACING}"
    pages = tuple(_page(p, glyphs.get(p.page_num, [])) for p in result.pages)
    return ParsedDocument(pages, PARSER, version)


def render_pages(data: bytes, pages: list[int], dpi: int = 100) -> dict[int, bytes]:
    """PNG of each page as a reader sees it. LiteParse renders from a file, so the bytes are
    written to a temporary one."""
    if not pages:
        return {}
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        shots = LiteParse(ocr_enabled=False, quiet=True, dpi=dpi).screenshot(
            f.name, page_numbers=pages
        )
    return {s.page_num: s.image_bytes for s in shots}
