"""The two page reads (sections, legend): one gateway call each, no retry, no repair, no second model.

The page goes in as delimited data (`ask` defuses a closing tag) and, when there is one, a rendered PNG.
A reply that fails its closed schema, a truncated one or a gateway error is an UNREAD page: `reading` is
None and `failure` says why. The task and the model are the gateway's business, not this file's.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from core.chunking import legend_schema
from core.chunking.legend_schema import LegendReading
from core.chunking.sections_schema import PROMPT_VERSION, PROMPTS, SectionsReading, ask
from core.chunking.vision import Extractor, reading_order_text
from core.llm.errors import GatewayError, OffSchemaError, OutputTruncatedError
from core.models.blocks import Page
from core.models.context import CallScope


@dataclass(frozen=True)
class PageRead[R: BaseModel]:
    reading: R | None  # None = the page is UNREAD
    failure: str | None  # "off_schema" | "truncated" | "gateway"
    prompt_version: str


async def _read[R: BaseModel](
    gateway: Extractor,
    page: Page,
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
            ask(reading_order_text(page)),
            schema,  # type: ignore[arg-type]  # Extractor is typed for the table reader only
            scope,
            images,
        )
    except OutputTruncatedError:  # before OffSchemaError: it is a subclass
        return PageRead(None, "truncated", version)
    except OffSchemaError:
        return PageRead(None, "off_schema", version)
    except GatewayError:
        return PageRead(None, "gateway", version)
    assert isinstance(reading, schema)
    return PageRead(reading, None, version)


async def llm_read_page(
    gateway: Extractor,
    page: Page,
    png: bytes | None,
    scope: CallScope,
    version: str = PROMPT_VERSION,
) -> PageRead[SectionsReading]:
    if version not in PROMPTS:
        raise ValueError(f"unknown sections prompt version: {version}")
    prompt = (PROMPTS[version], version, SectionsReading)
    return await _read(gateway, page, png, scope, prompt)


async def llm_read_legend(
    gateway: Extractor, page: Page, png: bytes | None, scope: CallScope
) -> PageRead[LegendReading]:
    prompt = (legend_schema.SYSTEM, legend_schema.PROMPT_VERSION, LegendReading)
    return await _read(gateway, page, png, scope, prompt)
