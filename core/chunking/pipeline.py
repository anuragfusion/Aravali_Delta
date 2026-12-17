"""PDF or server-rendered HTML bytes -> a parsed document. The one call the ingest job makes; the
page reader renders the pages it needs itself (ADR 0052)."""

from core.chunking.parse import parse_pdf
from core.models.blocks import ParsedDocument
from core.parsing.html import is_html, parse_html


def read_pdf(data: bytes) -> ParsedDocument:
    return parse_html(data) if is_html(data) else parse_pdf(data)
