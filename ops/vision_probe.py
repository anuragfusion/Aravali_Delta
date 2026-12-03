"""PROTOTYPE: read one PDF page with the vision model and show what survives the checks (ADR 0018).

    uv run python -m ops.vision_probe PATH/TO.pdf PAGE

Needs the dev stack (make dev): the call goes through LiteLLM like every model call.
"""

import asyncio
import os
import sys
from pathlib import Path

import httpx

from core.chunking.parse import parse_pdf, render_pages
from core.chunking.vision import PageReading, VisionResult, check_reading, read_page
from core.config.settings import get_settings
from core.llm.client import LlmGateway
from core.models.context import CallScope
from core.models.ids import uuid7
from core.models.spend import SpendRecord

DPI = 130  # small print (icons, footnote stars) needs more than the 100 dpi the render check uses


def _load_dev_env() -> None:
    for line in Path("ops/dev.env").read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


async def _drop(_: SpendRecord) -> None:  # a probe records no spend
    return None


async def probe(pdf: Path, page_no: int) -> tuple[PageReading, VisionResult]:
    _load_dev_env()
    data = pdf.read_bytes()
    png = render_pages(data, [page_no], dpi=DPI)[page_no]
    page = parse_pdf(data, target_pages=str(page_no)).pages[0]
    async with httpx.AsyncClient() as http:
        gateway = LlmGateway(get_settings(), http, _drop)
        reading = await read_page(gateway, png, CallScope("GLOBAL", str(uuid7())))
    return reading, check_reading(reading, page)


def main() -> None:
    reading, result = asyncio.run(probe(Path(sys.argv[1]), int(sys.argv[2])))
    print(
        f"tables={len(reading.tables)} lists={len(reading.lists)} legend={[(i.key, i.meaning) for i in reading.legend]}"
    )
    print(
        f"verified statements={len(result.statements)} rejected={len(result.rejected)} findings={[f.code for f in result.findings]}"
    )
    for s in result.statements[:5]:
        print("  ", s.basis, "|", s.text[:150])
    for r in result.rejected[:5]:
        print("  rejected:", r.what[:70], "->", r.reason)


if __name__ == "__main__":
    main()
