"""PDF or server-rendered HTML bytes -> parsed document and a verified analysis. The one call the
ingest job makes."""

from core.chunking.document import Analysis, analyse
from core.chunking.parse import parse_pdf, render_pages
from core.chunking.render import PageImage
from core.models.blocks import ParsedDocument
from core.parsing.html import is_html, parse_html


def read_pdf(data: bytes) -> tuple[ParsedDocument, Analysis]:
    """Parse, find the tables, render only the pages that hold one, and verify against the render.
    Server-rendered HTML takes the same path from a ParsedDocument on: no render, nothing to verify."""
    if is_html(data):
        doc = parse_html(data)
        return doc, analyse(doc)
    doc = parse_pdf(data)
    first = analyse(doc)
    # a legend's own page too: a fill read there may decide a colour two swatches share (ADR 0061)
    wanted = sorted(
        {m.page for m in first.matrices} | {m.legend_page or m.page for m in first.matrices}
    )
    widths = {p.number: p.width for p in doc.pages}
    images = {
        n: PageImage.from_png(png, widths[n]) for n, png in render_pages(data, wanted).items()
    }
    return doc, analyse(doc, images)
