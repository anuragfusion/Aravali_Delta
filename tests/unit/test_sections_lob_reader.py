"""The document read with the v3 sections prompt: reader version, the prompt actually sent, counts."""

import json
from typing import Any

from core.chunking import legend_schema, sections_schema
from core.chunking.read_page import llm_read_page
from core.enrichment.read_document import ReadConfig, read_document
from core.enrichment.reader_version import reader_version
from core.enrichment.sections_rows import Context
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import CallScope
from core.models.ingest import IncomingChunk

SCOPE = CallScope("GLOBAL", "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
CTX = Context("carrier-A", ())


class Fake:
    def __init__(self, sections: str = '{"sections": []}') -> None:
        self.sections, self.systems = sections, []

    async def llm_extract_page(
        self, system: str, data_text: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        self.systems.append(system)
        reply = '{"legend": []}' if system == legend_schema.SYSTEM else self.sections
        return schema.model_validate_json(reply)


def page(n: int, *words: str) -> Page:
    ws = tuple(Word(w, BBox(10, 10 + 12 * i, 40, 20 + 12 * i)) for i, w in enumerate(words))
    return Page(n, 600.0, 800.0, ws, ())


def doc(*words: str) -> ParsedDocument:
    return ParsedDocument((page(1, *words),), "p", "1")


def chunk(text: str = "Line A Class A") -> IncomingChunk:
    return IncomingChunk("h", "s", "p", "d", 0, text, 1, "prose", "carrier_published", page_start=1)


async def test_default_reader_version_is_unchanged_for_v2() -> None:
    cfg = ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX)
    got = (await read_document(Fake(), doc("x"), None, [], cfg)).reader_version  # type: ignore[arg-type]
    assert got == reader_version(sections_schema.SYSTEM + "\0" + legend_schema.SYSTEM, "alias-1")


async def test_v3_changes_the_reader_version() -> None:
    v2 = ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX)
    v3 = ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX, sections_version="sections-v3")
    a = (await read_document(Fake(), doc("x"), None, [], v2)).reader_version  # type: ignore[arg-type]
    b = (await read_document(Fake(), doc("x"), None, [], v3)).reader_version  # type: ignore[arg-type]
    assert a != b


async def test_llm_read_page_defaults_to_v2_and_v3_sends_the_v3_text() -> None:
    g = Fake()
    r2 = await llm_read_page(g, page(1, "x"), None, SCOPE)  # type: ignore[arg-type]
    r3 = await llm_read_page(g, page(1, "x"), None, SCOPE, "sections-v3")  # type: ignore[arg-type]
    assert g.systems == [sections_schema.SYSTEM, sections_schema.SYSTEM_V3]
    assert (r2.prompt_version, r3.prompt_version) == ("sections-v2", "sections-v3")
    try:
        await llm_read_page(g, page(1, "x"), None, SCOPE, "sections-v9")  # type: ignore[arg-type]
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown version must raise")


async def test_the_page_text_is_the_page_check_and_counts_aggregate_per_page() -> None:
    reply = json.dumps(
        {
            "sections": [
                {"line_of_business": "Line A", "classes": [{"label": "Class A"}]},
                {"line_of_business": "Made Up", "classes": [{"label": "Class A"}]},
                {"classes": [{"label": "Class A"}]},
            ]
        }
    )
    cfg = ReadConfig(scope=SCOPE, alias="a", ctx=CTX, sections_version="sections-v3")
    # two chunks of one page: the line is on the PAGE, whichever chunk it sits in
    cs = [chunk("Line A"), chunk("Class A")]
    out = await read_document(Fake(reply), doc("Line", "A", "Class", "A"), None, cs, cfg)  # type: ignore[arg-type]
    c = out.counts
    assert (c["lob_named"], c["lob_null"], c["lob_unverified"]) == (1, 1, 1)
    assert [x.wording for x in out.legend if x.kind == "lob"] == ["Line A"]
    assert all(r.draft.lob_code == "Line A" for _, d in out.rows for r in d.rows)
    assert "unverified_line_of_business" not in c
