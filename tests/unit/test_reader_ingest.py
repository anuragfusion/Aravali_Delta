"""The page reader in ingest (ADR 0052): silent GLOBAL documents only; a stored half is never read again;
a verified row is written only under a code a human confirmed, one row per code. Fictitious words and
codes only ("Widget Line", "code-A"): pure unit tests, no fixture, no seed."""

import json
from dataclasses import replace
from typing import Any

import pytest

from core.chunking.sections_schema import SectionsReading
from core.db.repositories.appetite import appetite_params
from core.enrichment.read_document import ReadConfig, version_for
from core.enrichment.reader_ingest import (
    EXTRACTOR,
    SECTIONS_VERSION,
    ReaderGiven,
    gate_open,
    llm_read_silent,
)
from core.enrichment.sections_rows import Context
from core.llm.errors import GatewayError
from core.models.appetite import AppetiteDraft
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import GLOBAL, CallScope
from core.models.ingest import IncomingChunk

SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
LINE = "Widget Line"
SECTIONS = {"sections": [{"line_of_business": LINE, "classes": [{"label": "Class A"}]}]}
LEGEND: dict[str, Any] = {"legend": []}


class Fake:
    """llm_extract_page by schema; counts every call; may fail one (page, kind)."""

    def __init__(self, fail: tuple[int, str] | None = None) -> None:
        self.calls: list[tuple[int, str]] = []
        self.fail = fail

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        kind = "sections" if schema is SectionsReading else "legend"
        n = 2 if "Gadget" in data else 1
        self.calls.append((n, kind))
        if (n, kind) == self.fail:
            raise GatewayError("down", status=503)
        return schema.model_validate(SECTIONS if kind == "sections" else LEGEND)


def page(n: int, first: str = "Widget") -> Page:
    words = (
        Word(first, BBox(10, 10, 60, 20)), Word("Line", BBox(65, 10, 90, 20)),
        Word("Class", BBox(10, 30, 40, 40)), Word("A", BBox(45, 30, 50, 40)),
    )  # fmt: skip
    return Page(n, 600.0, 800.0, words, ())


def doc(pages: int = 1) -> ParsedDocument:
    return ParsedDocument(
        tuple(page(i, "Widget" if i == 1 else "Gadget") for i in range(1, pages + 1)), "p", "1"
    )


def chunk(n: int = 1, text: str = f"{LINE}\nClass A") -> IncomingChunk:
    return IncomingChunk(
        f"h{n}", f"slot-{n}", "p", "d", n, text, 3, "prose", "carrier_published",
        jurisdiction_mode="unknown", page_start=n,
    )  # fmt: skip


def cfg() -> ReadConfig:
    return ReadConfig(SCOPE, "alias-test", Context("carrier-A", ()), sections_version="sections-v4")


RUN_VERSION = f"{version_for(cfg())}+{SECTIONS_VERSION}"


class Renders:
    def __init__(self) -> None:
        self.asked: list[list[int]] = []

    async def __call__(self, pages: list[int]) -> dict[int, bytes]:
        self.asked.append(pages)
        return {}


def given(stored: Any = None, codes: Any = None, render: Any = None) -> ReaderGiven:
    return ReaderGiven(stored or {}, codes or {}, render or Renders())


DRAFT = AppetiteDraft("GL", "Class Z", "target", "Z", 0.9, "Class Z", 1)


# ---- the gate ----------------------------------------------------------------------------------------


def test_the_gate_is_closed_when_the_setting_is_off() -> None:
    assert not gate_open(GLOBAL, False, [chunk()])


def test_the_gate_is_closed_when_any_chunk_already_has_appetite() -> None:
    assert not gate_open(GLOBAL, True, [chunk(1), replace(chunk(2), appetite=(DRAFT,))])


def test_the_gate_is_closed_for_a_tenant_document() -> None:
    assert not gate_open("agy_test", True, [chunk()])


def test_the_gate_opens_only_on_a_silent_global_document_with_the_setting_on() -> None:
    assert gate_open(GLOBAL, True, [chunk(1), chunk(2)])


# ---- behind the gate ---------------------------------------------------------------------------------


async def test_without_a_confirmed_code_a_verified_row_is_counted_and_never_written() -> None:
    gw = Fake()
    out = await llm_read_silent(gw, doc(), [chunk()], cfg(), given())  # type: ignore[arg-type]
    assert out.chunks[0].appetite == () and out.sections[0].appetite == ()
    assert out.counts == {
        "pages_unread": 0, "rows_verified": 1, "rows_written": 0, "rows_no_code": 1,
        "classes_verified_on_page": 0,  # B6: the read's count is in the run's counts too
    }  # fmt: skip
    assert out.reader_version == RUN_VERSION  # the replies' key + the section code (ADR 0053)
    assert ("lob", LINE) in {(c.kind, c.wording) for c in out.legend}  # queued for a person
    assert set(out.new_halves) == {(1, "sections"), (1, "legend")}
    assert sorted(gw.calls) == [(1, "legend"), (1, "sections")]


async def test_each_confirmed_code_gives_one_row_with_reader_provenance() -> None:
    codes = {(1, LINE): ("code-A", "code-B")}
    out = await llm_read_silent(Fake(), doc(), [chunk()], cfg(), given(codes=codes))  # type: ignore[arg-type]
    assert out.chunks[0].appetite == ()  # the rows sit on the section chunk (ADR 0053)
    rows = out.sections[0].appetite
    assert [r.lob_code for r in rows] == ["code-A", "code-B"]
    assert {r.appetite for r in rows} == {"unknown"}  # the table is empty: no level from anywhere
    prov = dict(rows[0].reader)
    assert prov["extractor"] == EXTRACTOR and prov["reader_version"] == RUN_VERSION
    assert prov["lob_text"] == LINE and "level_source" in prov and "review_reason" in prov
    assert out.counts is not None and out.counts["rows_written"] == 2
    assert out.counts["rows_no_code"] == 0


async def test_a_code_confirmed_for_another_page_or_wording_gives_no_row() -> None:
    codes = {(2, LINE): ("code-A",), (1, "Other Line"): ("code-B",)}
    out = await llm_read_silent(Fake(), doc(), [chunk()], cfg(), given(codes=codes))  # type: ignore[arg-type]
    assert out.chunks[0].appetite == () and out.sections[0].appetite == ()


async def test_all_replies_stored_means_zero_model_calls_and_identical_output() -> None:
    codes = {(1, LINE): ("code-A",)}
    first = await llm_read_silent(Fake(), doc(), [chunk()], cfg(), given(codes=codes))  # type: ignore[arg-type]
    gw, renders = Fake(), Renders()
    again = await llm_read_silent(
        gw, doc(), [chunk()], cfg(), given(first.new_halves, codes, renders)
    )  # type: ignore[arg-type]
    assert gw.calls == [] and renders.asked == [] and again.new_halves == {}
    assert (again.chunks, again.sections, again.legend, again.counts, again.reader_version) == (
        first.chunks, first.sections, first.legend, first.counts, first.reader_version,
    )  # fmt: skip


async def test_only_pages_with_a_missing_half_are_rendered_and_read() -> None:
    first = await llm_read_silent(Fake(), doc(2), [chunk(1), chunk(2)], cfg(), given())  # type: ignore[arg-type]
    stored = {k: v for k, v in first.new_halves.items() if k != (2, "legend")}
    gw, renders = Fake(), Renders()
    out = await llm_read_silent(
        gw, doc(2), [chunk(1), chunk(2)], cfg(), given(stored, None, renders)
    )  # type: ignore[arg-type]
    assert gw.calls == [(2, "legend")] and renders.asked == [[2]]
    assert set(out.new_halves) == {(2, "legend")}


async def test_a_failed_half_is_counted_unread_and_never_stored() -> None:
    gw = Fake(fail=(1, "sections"))
    out = await llm_read_silent(gw, doc(), [chunk()], cfg(), given())  # type: ignore[arg-type]
    assert out.counts is not None and out.counts["pages_unread"] == 1
    assert set(out.new_halves) == {(1, "legend")}
    assert out.chunks[0].appetite == () and out.sections == ()  # an unread page has no section


# ---- what is written ---------------------------------------------------------------------------------


def _prov(d: AppetiteDraft) -> dict[str, Any]:
    (p,) = appetite_params(replace(chunk(), appetite=(d,)))
    return dict(json.loads(p["prov"]))


def test_a_pattern_row_provenance_carries_no_reader_key() -> None:
    assert set(_prov(DRAFT)) == {"raw_label", "evidence", "footnote", "conditions"}


def test_a_reader_row_provenance_says_it_came_from_the_reader() -> None:
    reader = (("extractor", EXTRACTOR), ("reader_version", "r-test"), ("lob_text", LINE))
    prov = _prov(replace(DRAFT, reader=reader))
    assert (prov["extractor"], prov["reader_version"], prov["lob_text"]) == (
        EXTRACTOR, "r-test", LINE,
    )  # fmt: skip
    assert {k: v for k, v in prov.items() if k not in dict(reader)} == _prov(DRAFT)


@pytest.mark.parametrize("pages", [1, 2])
async def test_the_reader_reads_every_page_once_per_half(pages: int) -> None:
    gw = Fake()
    chunks = [chunk(i) for i in range(1, pages + 1)]
    await llm_read_silent(gw, doc(pages), chunks, cfg(), given())  # type: ignore[arg-type]
    assert len(gw.calls) == 2 * pages and len(set(gw.calls)) == 2 * pages
