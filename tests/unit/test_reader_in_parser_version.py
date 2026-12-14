"""ADR 0056 ruling R4: a document read by the structure reader carries the reader version in its parser
version, so a new model or prompt is an explicit re-baseline, never a silent change (invariant 3)."""

from dataclasses import replace

import pytest

from core.chunking.version import versions_for
from core.models.blocks import ParsedDocument

pytestmark = pytest.mark.unit
DOC = ParsedDocument((), "liteparse", "2.21.5")


def test_without_the_reader_the_parser_version_is_unchanged() -> None:
    assert versions_for(DOC).parser.startswith("liteparse/2.21.5+c")
    assert "+r" not in versions_for(DOC).parser.split("+c")[1]


def test_the_reader_version_is_part_of_the_parser_version() -> None:
    a, b = versions_for(replace(DOC, reader="r111")), versions_for(replace(DOC, reader="r222"))
    assert a.parser.endswith("+r111") and a.parser != b.parser != versions_for(DOC).parser


HTML = (
    b"<!doctype html><html><body><h1>Appetite</h1><p>"
    + b" ".join(b"word%d" % i for i in range(60))
    + b"</p></body></html>"
)


async def test_a_web_page_is_never_read_by_the_page_reader() -> None:
    """ADR 0056 decision 1 reads the pages of a PDF: a web page has none to render, so the reader is never
    asked (no model call) and the parser version carries no reader version."""
    from core.config.settings import Settings
    from core.ingest import derive_chunks

    asked: list[ParsedDocument] = []

    async def reader(doc: ParsedDocument, data: bytes) -> object:
        asked.append(doc)
        raise AssertionError("a web page was sent to the page reader")

    doc, _, chunks = await derive_chunks(Settings(), HTML, "carrier_published", reader)  # type: ignore[arg-type]
    assert asked == [] and doc.reader is None and chunks
