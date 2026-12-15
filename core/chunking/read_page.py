"""The two page reads (sections, legend): one gateway call each, no retry, no repair, no second model.

The page goes in as delimited data (`ask` defuses a closing tag) and, when there is one, a rendered PNG.
A reply that fails its closed schema, a truncated one or a gateway error is an UNREAD page: `reading` is
None and `failure` says why. The task and the model are the gateway's business, not this file's.
"""

from dataclasses import dataclass

import structlog
from pydantic import BaseModel

from core.chunking import legend_schema
from core.chunking.legend_schema import LegendReading
from core.chunking.sections_schema import PROMPT_VERSION, PROMPTS, SectionsReading, ask
from core.chunking.vision import Extractor, reading_order_text
from core.llm.errors import GatewayError, OffSchemaError, OutputTruncatedError, is_transient_status
from core.models.blocks import Page
from core.models.context import CallScope

log = structlog.get_logger()


@dataclass(frozen=True)
class PageRead[R: BaseModel]:
    reading: R | None  # None = the page is UNREAD
    # "off_schema" | "truncated" | "gateway" (may work later) | "rejected" (a 4xx that will not)
    failure: str | None
    prompt_version: str
    attempts: int = 1  # model calls it took (more than 1 only through read_document's retry)


async def _read[R: BaseModel](
    gateway: Extractor,
    text: str,
    png: bytes | None,
    scope: CallScope,
    prompt: tuple[str, str, type[R]],
) -> PageRead[R]:
    system, version, schema = prompt
    if png is not None and not png.startswith(b"\x89PNG"):
        raise ValueError("only a rendered PNG is sent to the model")
    images = () if png is None else (png,)
    try:
        reading = await gateway.llm_extract_page(
            system,
            ask(text),
            schema,  # type: ignore[arg-type]  # Extractor is typed for the table reader only
            scope,
            images,
        )
    except OutputTruncatedError:  # before OffSchemaError: it is a subclass
        return PageRead(None, "truncated", version)
    except OffSchemaError:
        return PageRead(None, "off_schema", version)
    except GatewayError as exc:
        if exc.status is None or is_transient_status(exc.status) or exc.status < 400:
            return PageRead(None, "gateway", version)
        # never exc.detail: it can quote the request
        log.warning("reader.page_rejected", status=exc.status)
        return PageRead(None, "rejected", version)
    assert isinstance(reading, schema)
    return PageRead(reading, None, version)


def _text(page: Page, png: bytes | None, with_text: bool) -> str:
    """The page text for the data block; with_text False sends an empty block, so a PNG is required."""
    if with_text:
        return reading_order_text(page)
    if png is None:
        raise ValueError("an image-only read needs a PNG")
    return ""


async def llm_read_page(  # noqa: PLR0913  # six: the owner-ordered with_text keyword
    gateway: Extractor,
    page: Page,
    png: bytes | None,
    scope: CallScope,
    version: str = PROMPT_VERSION,
    *,
    with_text: bool = True,
) -> PageRead[SectionsReading]:
    if version not in PROMPTS:
        raise ValueError(f"unknown sections prompt version: {version}")
    prompt = (PROMPTS[version], version, SectionsReading)
    return await _read(gateway, _text(page, png, with_text), png, scope, prompt)


async def llm_read_legend(
    gateway: Extractor, page: Page, png: bytes | None, scope: CallScope, *, with_text: bool = True
) -> PageRead[LegendReading]:
    prompt = (legend_schema.SYSTEM, legend_schema.PROMPT_VERSION, LegendReading)
    return await _read(gateway, _text(page, png, with_text), png, scope, prompt)
