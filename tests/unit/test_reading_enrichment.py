"""ADR 0056 ruling R1: a chunk a model's reading made never takes states from its own text. It takes the
guide's own scope (its title, or its "all 50 states" line) or stays unknown, and it never counts as a
second title. Synthetic sentences ("widgets"); the geography is the seed table's."""

import pytest

from core.enrichment.reference import Context, Reference
from core.enrichment.run import Env, KnownHashes, enrich_all
from core.models.context import CallScope
from core.models.ingest import IncomingChunk
from tests.unit.test_jurisdictions import JURS

pytestmark = pytest.mark.unit
REF = Reference(JURS)
TITLE = "Small Business Appetite Guide - Arizona"
NOT_IN = "Widgets not available in Arizona, Colorado and Texas."


def chunk(text: str, reader: str | None = None, page: int = 1) -> IncomingChunk:
    return IncomingChunk(
        f"h-{abs(hash((text, reader))) % 10**8}", f"s-{text[:10]}-{reader}", "Doc", "Doc", 0, text, 5,
        "prose", "carrier_published", page_start=page, reader_version=reader,
    )  # fmt: skip


async def run(*chunks: IncomingChunk) -> list[IncomingChunk]:
    env = Env(None, REF, Context(country="US"), CallScope("GLOBAL", "t"), 20, False)
    return await enrich_all(list(chunks), KnownHashes(), env)


async def test_a_reading_chunk_naming_a_state_in_its_text_stays_unknown() -> None:
    rule, read = await run(chunk(NOT_IN), chunk(NOT_IN, reader="r1"))
    assert (
        read.jurisdiction_mode == "unknown"
        and read.jurisdictions == ()
        and read.jurisdiction_exclusions == ()
    )
    assert rule.jurisdiction_exclusions == ("US-AZ", "US-CO", "US-TX")  # today's chunks as before


async def test_a_reading_chunk_takes_the_guides_own_title_scope() -> None:
    _, read = await run(chunk(TITLE), chunk("Widgets | Line 1: Yes", reader="r1"))
    assert (read.jurisdiction_mode, read.jurisdictions, read.mode_inherited) == (
        "explicit_inclusion",
        ("US-AZ",),
        True,
    )


async def test_a_reading_chunk_repeating_the_title_is_not_a_second_title() -> None:
    _, _, body = await run(
        chunk(TITLE), chunk(TITLE, reader="r1"), chunk("Plain widget text", page=2)
    )
    assert body.jurisdictions == ("US-AZ",)


async def test_a_reading_chunk_says_which_reader_made_it() -> None:
    (read,) = await run(chunk("Widgets | Line 1: Yes", reader="r1"))
    assert read.provenance["structure_reader"]["value"] == "r1"
    assert read.provenance["structure_reader"]["method"] == "llm"
