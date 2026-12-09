"""The corpus export: a document nobody could find is LISTED, never left out in silence."""

import asyncio
import io
import json
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pytest

from ops.export_corpus import export

pytestmark = pytest.mark.unit


def pdf_bytes() -> bytes:
    """One blank page: a real PDF, built in memory."""
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(612, 792)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_found_documents_are_written_and_a_missing_one_is_named(tmp_path: Path) -> None:
    data = pdf_bytes()

    async def fetch(_sid: str, sha: str) -> bytes | None:
        return data if sha == "have" else None

    lines = ["s1|have|carrier-A|a.pdf", "s2|gone|carrier-B|b.pdf"]
    added, missing = asyncio.run(export(lines, tmp_path, fetch))
    assert (added, missing) == (1, ["b.pdf"])
    (doc,) = json.loads((tmp_path / "manifest.json").read_text())
    assert (
        doc["carrier"] == "carrier-A"
        and doc["pages"][0]["n"] == 1
        and (tmp_path / "have.pdf").exists()
    )


def test_a_second_run_adds_only_what_is_new(tmp_path: Path) -> None:
    data = pdf_bytes()

    async def fetch(_s: str, _h: str) -> bytes | None:
        return data

    asyncio.run(export(["s1|h1|carrier-A|a.pdf"], tmp_path, fetch))
    added, _ = asyncio.run(
        export(["s1|h1|carrier-A|a.pdf", "s2|h2|carrier-B|b.pdf"], tmp_path, fetch)
    )
    assert added == 1 and len(json.loads((tmp_path / "manifest.json").read_text())) == 2
