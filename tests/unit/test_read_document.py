"""The document read (shadow): both reads on every page, failures listed, nothing written, no level
from the model. Fictitious words only."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from core.chunking import legend_schema, sections_schema
from core.enrichment import read_document as rd
from core.enrichment.read_document import ReadConfig, read_document
from core.enrichment.sections_rows import Context
from core.llm.errors import GatewayError, OffSchemaError
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import CallScope
from core.models.ingest import IncomingChunk
from tests.conftest import build_settings

SCOPE = CallScope("GLOBAL", "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
CTX = Context(carrier="carrier-A", lobs=("GL",))
SECTIONS = json.dumps({"sections": [{"heading": "Class A", "classes": [{"label": "Class A"}]}]})
LEGEND = json.dumps({"legend": [{"mark": "x", "wording": "words", "evidence": "x = words"}]})


class Fake:
    def __init__(
        self,
        sections: Any = SECTIONS,
        legend: str = LEGEND,
        fail: dict[tuple[int, str], Exception] | None = None,
        delay: dict[int, float] | None = None,
    ) -> None:
        self.sections, self.legend = sections, legend
        self.fail, self.delay = fail or {}, delay or {}
        self.calls: list[tuple[int, str]] = []

    async def llm_extract_page(
        self, system: str, data_text: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        kind = "sections" if system == sections_schema.SYSTEM else "legend"
        page = int(data_text.split("PAGE")[1].split()[0]) if "PAGE" in data_text else 0
        self.calls.append((page, kind))
        await asyncio.sleep(self.delay.get(page, 0))
        if (page, kind) in self.fail:
            raise self.fail[(page, kind)]
        reply = self.sections if kind == "sections" else self.legend
        if isinstance(reply, dict):
            reply = reply[page]
        try:
            return schema.model_validate_json(reply)
        except ValidationError as e:
            raise OffSchemaError("off schema") from e


def page(n: int) -> Page:
    return Page(n, 600.0, 800.0, (Word(f"PAGE{n}", BBox(10, 10, 40, 20)),), ())


def chunk(n: int, text: str = "Class A\nPAGE", ordinal: int = 0) -> IncomingChunk:
    return IncomingChunk(
        f"h{n}{ordinal}",
        "s",
        "p",
        "d",
        ordinal,
        text,
        1,
        "prose",
        "carrier_published",
        page_start=n,
    )


def doc(n: int) -> ParsedDocument:
    return ParsedDocument(tuple(page(i) for i in range(1, n + 1)), "p", "1")


def cfg(**kw: Any) -> ReadConfig:
    return ReadConfig(scope=SCOPE, alias="alias-1", ctx=CTX, **kw)


async def test_a_model_level_never_reaches_a_row() -> None:
    bad = json.dumps({"sections": [{"classes": [{"label": "Class A", "level": "target"}]}]})
    r = await read_document(Fake(sections=bad), doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert r.unread_pages == (1,) and r.failures[1] == ("sections:off_schema",) and r.rows == ()
    ok = json.dumps({"sections": [{"classes": [{"label": "Class A", "printed_status": "word"}]}]})
    r = await read_document(Fake(sections=ok), doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    ((_, drafts),) = r.rows
    assert [x.draft.appetite for x in drafts.rows] == ["unknown"]


async def test_an_unread_page_is_listed_not_given_empty_rows() -> None:
    g = Fake(fail={(2, "sections"): GatewayError("x")})
    r = await read_document(g, doc(2), None, [chunk(1), chunk(2)], cfg())  # type: ignore[arg-type]
    assert r.unread_pages == (2,) and r.failures == {2: ("sections:gateway",)}
    assert [c.page_start for c, _ in r.rows] == [1]
    assert r.counts["pages_unread"] == 1 and r.counts["pages_total"] == 2


async def test_the_legend_call_runs_on_every_page() -> None:
    g = Fake()
    await read_document(g, doc(3), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert sorted(g.calls) == [(p, k) for p in (1, 2, 3) for k in ("legend", "sections")]


async def test_a_failed_page_does_not_stop_the_others() -> None:
    g = Fake(fail={(1, "sections"): GatewayError("x"), (1, "legend"): GatewayError("x")})
    r = await read_document(g, doc(3), None, [chunk(i) for i in (1, 2, 3)], cfg())  # type: ignore[arg-type]
    assert r.unread_pages == (1,) and r.failures[1] == ("sections:gateway", "legend:gateway")
    assert [c.page_start for c, _ in r.rows] == [2, 3]


async def test_a_legend_failure_lists_the_page_but_keeps_its_rows() -> None:
    g = Fake(fail={(1, "legend"): OffSchemaError("x")})
    r = await read_document(g, doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert r.unread_pages == (1,) and r.failures == {1: ("legend:off_schema",)}
    assert len(r.rows) == 1 and r.legend == tuple(c for c in r.legend if c.kind == "heading")


async def test_reader_version_changes_with_the_prompt_and_with_the_alias() -> None:
    async def v(**kw: Any) -> str:
        return (await read_document(Fake(), doc(1), None, [], cfg(**kw))).reader_version  # type: ignore[arg-type]

    a = await v()
    assert a == await v()
    other = ReadConfig(scope=SCOPE, alias="alias-2", ctx=CTX)
    assert a != (await read_document(Fake(), doc(1), None, [], other)).reader_version  # type: ignore[arg-type]


async def test_no_fallback_model_is_used_under_one_reader_version() -> None:
    g = Fake(sections='{"sections": 3}', fail={(2, "legend"): GatewayError("x")})
    await read_document(g, doc(2), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert sorted(g.calls) == [(1, "legend"), (1, "sections"), (2, "legend"), (2, "sections")]


async def test_an_item_verified_in_one_chunk_is_not_unverified_for_the_page() -> None:
    chunks = [chunk(1, "Class A here", 0), chunk(1, "nothing here", 1)]
    r = await read_document(Fake(), doc(1), None, chunks, cfg())  # type: ignore[arg-type]
    assert r.counts["unverified_class"] == 0
    r = await read_document(Fake(), doc(1), None, [chunks[1]], cfg())  # type: ignore[arg-type]
    assert r.counts["unverified_class"] == 1


async def test_results_are_in_page_order_whatever_the_concurrency() -> None:
    g = Fake(delay={1: 0.06, 2: 0.03, 3: 0.0})
    cs = [chunk(i) for i in (1, 2, 3)]
    r = await read_document(g, doc(3), None, cs, cfg(concurrency=3))  # type: ignore[arg-type]
    assert [c.page_start for c, _ in r.rows] == [1, 2, 3]
    assert [c.page for c in r.legend if c.kind == "heading"] == [1, 2, 3]


async def test_no_row_tol_means_no_geometry(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    real = rd.rows_from_reading

    def spy(reading: Any, chunk: Any, table: Any, ctx: Any, geo: Any) -> Any:
        seen.append(geo)
        return real(reading, chunk, table, ctx, geo)

    monkeypatch.setattr(rd, "rows_from_reading", spy)
    await read_document(Fake(), doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    await read_document(Fake(), doc(1), None, [chunk(1)], cfg(row_tol=3.0))  # type: ignore[arg-type]
    # owner ruling 2026-12-11 (heading above classes): geometry is always built; row_tol None is
    # carried as None and fails closed for a status (test_sections_rows: ..._row_tolerance_is_none)
    assert seen[0].row_tol is None and seen[1].row_tol == 3.0


def _src() -> str:
    return Path(rd.__file__).read_text(encoding="utf-8")


def test_read_document_never_imports_wording() -> None:
    assert "enrichment.wording" not in _src() and "import wording" not in _src()
    assert "level_words" not in _src() and "enrichment.wording" not in _src()


def test_read_document_names_no_model() -> None:
    src = _src().lower()
    for word in ("claude", "gpt", "anthropic", "openai", "bedrock", "sonnet", "haiku", "gemini"):
        assert word not in src
    assert legend_schema.SYSTEM  # the prompts are read from their own modules


async def test_derive_of_saved_and_loaded_pairs_equals_read_document() -> None:
    g = Fake(fail={(2, "legend"): GatewayError("x")})
    d, cs = doc(3), [chunk(i) for i in (1, 2, 3)]
    want = await read_document(g, d, None, cs, cfg())  # type: ignore[arg-type]
    pairs = await rd.read_pages(Fake(fail={(2, "legend"): GatewayError("x")}), d, None, cfg())  # type: ignore[arg-type]
    saved = json.loads(json.dumps({n: rd.save_pair(p) for n, p in pairs.items()}))
    back = {int(n): rd.load_pair(v) for n, v in saved.items()}
    assert back == pairs
    assert rd.derive(d, back, cs, cfg()) == want
    assert want.unread_pages == (2,) and want.reader_version


async def test_wrapped_counts_are_zero_when_wrap_is_off() -> None:
    r = await read_document(Fake(), doc(1), None, [chunk(1)], cfg())  # type: ignore[arg-type]
    assert (r.counts["classes_wrapped"], r.counts["headings_wrapped"]) == (0, 0)


def test_the_reader_renders_pages_at_the_configured_dpi(monkeypatch: pytest.MonkeyPatch) -> None:
    import ops.read_document as rd

    seen: dict[str, object] = {}

    def fake(data: bytes, pages: list[int], dpi: int = 100) -> dict[int, bytes]:
        seen["dpi"], seen["pages"] = dpi, pages
        return {p: b"png" for p in pages}

    import core.chunking.parse as parse

    monkeypatch.setattr(parse, "render_pages", fake)
    out = rd.render_for_reader(b"pdf", [1, 2], build_settings(reader_dpi=137))
    assert seen == {"dpi": 137, "pages": [1, 2]} and set(out) == {1, 2}


async def test_a_rejected_page_round_trips_through_save_and_load() -> None:
    d = doc(1)
    pairs = await rd.read_pages(
        Fake(fail={(1, "legend"): GatewayError("x", status=400)}), d, None, cfg()
    )  # type: ignore[arg-type]
    assert pairs[1][1].failure == "rejected"
    back = rd.load_pair(json.loads(json.dumps(rd.save_pair(pairs[1]))))
    assert back[1].failure == "rejected" and back == pairs[1]
    out = rd.derive(d, {1: back}, [chunk(1)], cfg())
    assert out.unread_pages == (1,) and out.failures == {1: ("legend:rejected",)}


# --- stored replies (ADR 0051): a stored half is never read again; a failed half is never stored


async def _stored(d: ParsedDocument) -> dict[tuple[int, str], Any]:
    pairs = await rd.read_pages(Fake(), d, None, cfg())  # type: ignore[arg-type]
    halves = {(n, k): v for n, p in pairs.items() for k, v in rd.save_pair(p).items()}
    return {(n, k): json.loads(json.dumps(v)) for (n, k), v in halves.items()}


async def test_all_halves_stored_means_no_model_call_and_the_same_derive() -> None:
    d, cs = doc(2), [chunk(1), chunk(2)]
    want = await read_document(Fake(), d, None, cs, cfg())  # type: ignore[arg-type]
    g = Fake()
    pairs, new = await rd.read_missing(g, d, None, cfg(), await _stored(d))  # type: ignore[arg-type]
    assert g.calls == [] and new == {}
    assert rd.derive(d, pairs, cs, cfg()) == want


async def test_one_missing_half_means_exactly_one_model_call() -> None:
    d = doc(2)
    stored = await _stored(d)
    del stored[(2, "legend")]
    g = Fake()
    pairs, new = await rd.read_missing(g, d, None, cfg(), stored)  # type: ignore[arg-type]
    assert g.calls == [(2, "legend")] and set(new) == {(2, "legend")}
    assert new[(2, "legend")] == rd.save_pair(pairs[2])["legend"]


async def test_a_failed_half_is_never_returned_for_storing() -> None:
    g = Fake(fail={(1, "sections"): GatewayError("x"), (2, "legend"): OffSchemaError("x")})
    pairs, new = await rd.read_missing(g, doc(2), None, cfg(), {})  # type: ignore[arg-type]
    assert set(new) == {(1, "legend"), (2, "sections")}
    assert pairs[1][0].failure == "gateway" and pairs[2][1].failure == "off_schema"


def test_version_for_equals_what_derive_reports() -> None:
    for c in (cfg(), ReadConfig(scope=SCOPE, alias="alias-2", ctx=CTX)):
        assert rd.version_for(c) == rd.derive(doc(0), {}, [], c).reader_version
