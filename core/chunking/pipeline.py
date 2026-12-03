"""PDF bytes -> parsed document and a verified analysis. The one call the ingest job makes."""

from core.chunking.document import Analysis, analyse
from core.chunking.parse import parse_pdf, render_pages
from core.chunking.render import PageImage
from core.models.blocks import ParsedDocument


def read_pdf(data: bytes) -> tuple[ParsedDocument, Analysis]:
    """Parse, find the tables, render only the pages that hold one, and verify against the render."""
    doc = parse_pdf(data)
    first = analyse(doc)
    wanted = sorted({m.page for m in first.matrices})
    widths = {p.number: p.width for p in doc.pages}
    images = {
        n: PageImage.from_png(png, widths[n]) for n, png in render_pages(data, wanted).items()
    }
    return doc, analyse(doc, images)
