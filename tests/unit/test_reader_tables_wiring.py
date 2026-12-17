"""The tables half's wiring (ADR 0058, T4): off by default and then exactly as before; on, read on every
page (D3), stored under its OWN version key (D4), and its cells replace the mark search. The table step
itself (T2/T3) is faked here: these tests check the wiring only. Fictitious words only."""

from dataclasses import replace
from typing import Any

import pytest

from core.chunking import legend_schema, sections_schema
from core.chunking.legend_schema import LegendReading
from core.chunking.sections_schema import SectionsReading
from core.chunking.tables_schema import SYSTEM as TABLES_SYSTEM
from core.chunking.tables_schema import TablesReading
from core.config.settings import Settings
from core.enrichment import reader_ingest, table_reader
from core.enrichment.grid_rows import CellConfig, CellMeaning
from core.enrichment.read_document import (
    KINDS,
    TABLES,
    kinds_for,
    tables_version_for,
    version_for,
    versions_for,
)
from core.enrichment.reader_ingest import SECTIONS_VERSION, llm_read_silent, run_version
from core.enrichment.reader_version import reader_version
from core.enrichment.table_reader import TableCells
from core.llm.errors import OffSchemaError
from core.reader_run import read_config_for
from ops.backfill_reader_entries import entries_from_stored, missing_pages
from tests.unit.test_reader_ingest import RUN_VERSION, Renders, cfg, chunk, doc, given

pytestmark = pytest.mark.unit


class Gw:
    """By schema: sections, legend, or tables ({"tables": []}); may refuse the tables half off-schema."""

    def __init__(self, off_schema_tables: int | None = None) -> None:
        self.calls: list[tuple[int, str]] = []
        self.off = off_schema_tables

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        n = 2 if "Gadget" in data else 1
        kind = {SectionsReading: "sections", LegendReading: "legend", TablesReading: TABLES}[schema]
        self.calls.append((n, kind))
        if kind == TABLES and n == self.off:
            raise OffSchemaError("off")
        reply = {
            "sections": {"sections": [{"line_of_business": "Widget Line",
                                       "classes": [{"label": "Class A"}]}]},
            "legend": {"legend": []},
            TABLES: {"tables": []},
        }[kind]  # fmt: skip
        return schema.model_validate(reply)


class FakeTables:
    """Stands in for T3: records what it was given, returns no cell."""

    def __init__(self, render: list[int] | None = None) -> None:
        self.readings: dict[int, Any] = {}
        self.images: dict[int, Any] = {}
        self.render = render or []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> "FakeTables":
        def cells(doc: Any, readings: Any, secs: Any, legend: Any, images: Any, cc: Any) -> Any:  # noqa: PLR0913
            self.readings, self.images = dict(readings), dict(images)
            return TableCells()

        monkeypatch.setattr(table_reader, "table_cells", cells)
        monkeypatch.setattr(table_reader, "pages_to_render", lambda *a: list(self.render))
        monkeypatch.setattr(table_reader, "table_counts", lambda c: {"table_fake": 7})
        return self


def on() -> Any:
    return replace(cfg(), tables=True, cells=CellConfig(None, 0.0, None))


@pytest.fixture
def no_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("the table reader ran with tables off")

    for name in ("table_cells", "pages_to_render", "table_counts"):
        monkeypatch.setattr(table_reader, name, boom)


# ---- the version keys (D4) ---------------------------------------------------------------------------


def test_version_for_is_unchanged_so_every_stored_sections_and_legend_reply_stays_valid() -> None:
    c = cfg()
    system = sections_schema.PROMPTS[c.sections_version] + "\0" + legend_schema.SYSTEM
    assert version_for(c) == reader_version(system, c.alias)
    assert version_for(on()) == version_for(c)  # the flag is not in the replies' key


def test_the_tables_version_is_its_own_key_from_its_prompt_alias_and_model() -> None:
    c = on()
    assert tables_version_for(c) == reader_version(TABLES_SYSTEM, c.alias)
    assert tables_version_for(c) != version_for(c)
    tagged = replace(c, model_tag="model-x")
    assert tables_version_for(tagged) == reader_version(TABLES_SYSTEM, f"{c.alias}|model-x")
    assert tables_version_for(replace(c, alias="other")) != tables_version_for(c)


def test_versions_and_kinds_name_the_tables_half_only_when_it_is_on() -> None:
    assert kinds_for(cfg()) == KINDS and TABLES not in versions_for(cfg())
    assert kinds_for(on()) == (*KINDS, TABLES)
    assert versions_for(on()) == {
        "sections": version_for(on()), "legend": version_for(on()), TABLES: tables_version_for(on()),
    }  # fmt: skip


def test_the_run_version_is_unchanged_off_and_names_the_tables_version_on() -> None:
    assert run_version(cfg()) == RUN_VERSION == f"{version_for(cfg())}+{SECTIONS_VERSION}"
    assert run_version(on()) == f"{RUN_VERSION}+{tables_version_for(on())}"  # invariant 3: new


def test_read_config_for_takes_the_flag_from_settings_and_it_is_off_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(
        "READER_TABLES_ENABLED", raising=False
    )  # a shell running a tables read sets it
    s = Settings()
    assert s.reader_tables_enabled is False
    assert read_config_for(s, "GLOBAL", "t", None).tables is False
    s_on = s.model_copy(update={"reader_tables_enabled": True})
    assert read_config_for(s_on, "GLOBAL", "t", None).tables is True


# ---- flag off: exactly as before ---------------------------------------------------------------------


async def test_with_tables_off_no_tables_half_is_read_and_the_table_reader_never_runs(
    no_tables: None,
) -> None:
    gw = Gw()
    out = await llm_read_silent(gw, doc(), [chunk()], cfg(), given())  # type: ignore[arg-type]
    assert sorted(gw.calls) == [(1, "legend"), (1, "sections")]
    assert set(out.new_halves) == {(1, "sections"), (1, "legend")}
    assert out.reader_version == RUN_VERSION
    assert out.counts == {
        "pages_unread": 0, "rows_verified": 1, "rows_written": 0, "rows_no_code": 1,
        "classes_verified_on_page": 0,
    }  # fmt: skip


async def test_with_tables_on_and_no_cell_config_the_table_step_is_skipped_like_the_mark_search(
    no_tables: None,
) -> None:
    c = replace(on(), cells=None)
    out = await llm_read_silent(Gw(), doc(), [chunk()], c, given())  # type: ignore[arg-type]
    assert (1, TABLES) in out.new_halves  # read and stored; no cell step (ADR 0055 B6)
    assert out.counts is not None and out.counts["tables_pages_unread"] == 0


def test_missing_pages_counts_a_tables_half_only_when_tables_are_on() -> None:
    stored = {(1, k): {} for k in KINDS}
    assert missing_pages(doc(), stored) == []
    assert missing_pages(doc(), stored, kinds_for(on())) == [1]
    assert missing_pages(doc(), stored | {(1, TABLES): {}}, kinds_for(on())) == []


# ---- flag on -----------------------------------------------------------------------------------------


async def test_with_tables_on_every_page_gets_one_tables_read_stored_as_a_new_half(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeTables().install(monkeypatch)

    async def no_mark_search(*a: Any, **k: Any) -> Any:
        raise AssertionError("the mark search ran with tables on")

    monkeypatch.setattr(reader_ingest, "_grid_cells", no_mark_search)
    gw, renders = Gw(), Renders()
    chunks = [chunk(1), chunk(2)]
    out = await llm_read_silent(gw, doc(2), chunks, on(), given(render=renders))  # type: ignore[arg-type]
    assert sorted(gw.calls) == sorted((n, k) for n in (1, 2) for k in (*KINDS, TABLES))
    assert renders.asked == [[1, 2]]  # one render for every page with a missing half
    assert {k for k in out.new_halves if k[1] == TABLES} == {(1, TABLES), (2, TABLES)}
    assert fake.readings == {1: TablesReading(tables=[]), 2: TablesReading(tables=[])}
    assert out.reader_version == run_version(on())
    assert out.counts is not None and out.counts["table_fake"] == 7
    assert out.counts["tables_pages_unread"] == 0


async def test_with_tables_on_and_every_half_stored_no_model_call_and_the_same_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeTables().install(monkeypatch)
    first = await llm_read_silent(Gw(), doc(), [chunk()], on(), given())  # type: ignore[arg-type]
    gw, renders = Gw(), Renders()
    again = await llm_read_silent(
        gw, doc(), [chunk()], on(), given(first.new_halves, None, renders)
    )  # type: ignore[arg-type]
    assert gw.calls == [] and renders.asked == [] and again.new_halves == {}
    assert (again.sections, again.legend, again.counts, again.reader_version) == (
        first.sections, first.legend, first.counts, first.reader_version,
    )  # fmt: skip


async def test_stored_sections_and_legend_are_reused_and_only_the_tables_half_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeTables().install(monkeypatch)
    off = await llm_read_silent(Gw(), doc(), [chunk()], cfg(), given())  # type: ignore[arg-type]
    gw, renders = Gw(), Renders()
    out = await llm_read_silent(gw, doc(), [chunk()], on(), given(off.new_halves, None, renders))  # type: ignore[arg-type]
    assert gw.calls == [(1, TABLES)] and set(out.new_halves) == {(1, TABLES)}  # D4
    assert renders.asked == [[1]]  # the tables read gets the page image as the other halves do


async def test_the_pages_the_table_step_names_are_rendered_with_no_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeTables().install(monkeypatch)
    first = await llm_read_silent(Gw(), doc(2), [chunk(1), chunk(2)], on(), given())  # type: ignore[arg-type]
    FakeTables(render=[2]).install(monkeypatch)
    gw, renders = Gw(), Renders()
    await llm_read_silent(
        gw, doc(2), [chunk(1), chunk(2)], on(), given(first.new_halves, None, renders)
    )  # type: ignore[arg-type]
    assert gw.calls == [] and renders.asked == [[2]]


async def test_an_off_schema_tables_reply_is_never_stored_and_counts_the_page_unread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeTables().install(monkeypatch)
    gw = Gw(off_schema_tables=1)
    c = replace(on(), attempts=2)
    out = await llm_read_silent(gw, doc(), [chunk()], c, given())  # type: ignore[arg-type]
    assert gw.calls.count((1, TABLES)) == 2  # asked again, as the other halves are
    assert (1, TABLES) not in out.new_halves and set(out.new_halves) == {
        (1, "sections"),
        (1, "legend"),
    }
    assert fake.readings == {1: None}  # unread, never an empty reading
    assert out.counts is not None and out.counts["tables_pages_unread"] == 1
    assert out.counts["pages_unread"] == 0  # the other halves' count is unchanged


async def test_a_page_already_rendered_for_the_model_is_not_rendered_again_for_the_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeTables(render=[1]).install(monkeypatch)
    renders = Renders()
    await llm_read_silent(Gw(), doc(2), [chunk(1), chunk(2)], on(), given(render=renders))  # type: ignore[arg-type]
    assert renders.asked == [[1, 2]]  # page 1 was rendered for the reads: no second render


async def test_the_entries_backfill_skips_a_source_missing_a_tables_half_when_tables_are_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeTables().install(monkeypatch)
    off = await llm_read_silent(Gw(), doc(), [chunk()], cfg(), given())  # type: ignore[arg-type]
    out = await entries_from_stored(doc(), [chunk()], on(), off.new_halves, Renders(), True)
    assert isinstance(out, str) and "missing" in out  # NoModel would refuse the read: a named skip
    assert await entries_from_stored(doc(), [chunk()], cfg(), off.new_halves, Renders(), True) == (
        off.legend
    )


async def test_with_tables_on_each_measured_mark_group_is_queued_once_for_a_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR 0058 option 1: a mark cell's group goes to the confirm queue as a `mark` entry; a text-key
    wording does not. With tables off the table step never runs, so nothing is queued."""
    key = "mark glyph u2022 aa0000"
    hit = CellMeaning("Class A", "Column A", key, "ok", False, ())
    text = CellMeaning("Class A", "Column B", "Yes", "ok", False, ())
    monkeypatch.setattr(table_reader, "table_cells", lambda *a: TableCells({1: (hit, hit, text)}))
    monkeypatch.setattr(table_reader, "pages_to_render", lambda *a: [])
    out = await llm_read_silent(Gw(), doc(), [chunk()], on(), given())  # type: ignore[arg-type]
    marks = [e for e in out.legend if e.kind == "mark"]
    assert [(e.page, e.wording) for e in marks] == [(1, key)]
    assert out.cells == {1: (hit, hit, text)}  # the review tools see the cells the rows came from
