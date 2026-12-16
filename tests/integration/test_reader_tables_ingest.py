"""The tables half in live ingest (ADR 0058, T4), on the REAL silent Arch document.

The gateway replays Arch's recorded sections and legend replies, and answers every tables read with NO
table (`{"tables": []}`): nothing here claims what any table holds. Off: exactly as before. On: one tables
call per page (D3), stored under its own key and never read again; the stored sections and legend
replies are reused, never re-read (D4); turning it on is a new reader version (invariant 3). Skipped if
the sample is absent.
"""

from typing import Any
from uuid import uuid4

import pytest

from core.chunking.tables_schema import TablesReading
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories import reader_replies as rr
from core.enrichment.read_document import tables_version_for, version_for
from core.enrichment.reader_ingest import SECTIONS_VERSION, run_version
from core.hashing.hashes import raw_hash
from core.ingest import run_ingest
from core.ingest_trigger import start_rebaseline
from core.llm.errors import OffSchemaError
from core.models.runs import Queue
from core.reader_run import read_config_for
from tests.g2c_release_helpers import Enqueued, q
from tests.ingest_helpers import deps, salted
from tests.integration.test_reader_ingest import Replay, World, world

pytestmark = pytest.mark.integration
TABLES = "tables"


class TablesReplay(Replay):
    """Arch's recorded halves, and an empty tables reply; may refuse one page's tables read."""

    def __init__(self, data: bytes, off_schema_page: int | None = None) -> None:
        super().__init__(data)
        self.off = off_schema_page

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        if schema is not TablesReading:
            return await super().llm_extract_page(system, data, schema, scope, images)
        n = self.page_of[data]
        self.extract.append((n, TABLES))
        if n == self.off:
            raise OffSchemaError("off-schema")
        return TablesReading(tables=[])


def use(w: World, tables: bool, off_schema_page: int | None = None) -> World:
    s = w.deps.settings.model_copy(update={"reader_tables_enabled": tables})
    w.gw = TablesReplay(w.data, off_schema_page)
    w.deps = deps(w.engines, s, Queue.GLOBAL, w.store, w.gw)
    return w


def turn(w: World, tables: bool) -> None:
    """The same gateway (its calls keep counting), the flag changed."""
    s = w.deps.settings.model_copy(update={"reader_tables_enabled": tables})
    w.deps = deps(w.engines, s, Queue.GLOBAL, w.store, w.gw)


async def replies(w: World) -> list[tuple[int, str, str]]:
    raw = raw_hash(salted(w.data, w.source))
    rows = await q(w.engines, "SELECT page, reader, reader_version FROM reader_replies "
                   "WHERE raw_hash = :h ORDER BY 1, 2", h=raw)  # fmt: skip
    return [tuple(r) for r in rows]


def cfg(w: World) -> Any:
    return read_config_for(w.deps.settings, "GLOBAL", "t", None)


def tables_calls(w: World) -> list[int]:
    return sorted(n for n, k in w.gw.extract if k == TABLES)


async def test_with_tables_off_the_run_reads_stores_and_versions_exactly_as_before(
    engines: Any, settings: Settings
) -> None:
    w = use(await world(engines, settings), tables=False)
    assert (await w.ingest()).outcome == "ok"
    assert len(w.gw.extract) == 6 and tables_calls(w) == []  # 3 pages x 2 halves
    v = version_for(cfg(w))
    assert await replies(w) == [(n, k, v) for n in (1, 2, 3) for k in ("legend", "sections")]
    version, counts = await w.last_ok()
    assert version == run_version(cfg(w)) == f"{v}+{SECTIONS_VERSION}"
    assert not any(k.startswith(("table_", "tables_")) for k in counts)


async def test_with_tables_on_each_page_is_read_once_stored_under_its_own_key_and_never_again(
    engines: Any, settings: Settings
) -> None:
    w = use(await world(engines, settings), tables=True)
    assert (await w.ingest()).outcome == "ok"
    assert tables_calls(w) == [1, 2, 3]  # D3: every page, once
    v, tv = version_for(cfg(w)), tables_version_for(cfg(w))
    stored = await replies(w)
    assert [(n, ver) for n, k, ver in stored if k == TABLES] == [(1, tv), (2, tv), (3, tv)]
    assert {ver for _, k, ver in stored if k != TABLES} == {v}  # the other halves' key unchanged
    version, counts = await w.last_ok()
    assert version == run_version(cfg(w)) and version.endswith(f"+{tv}")
    assert counts["tables_pages_unread"] == 0
    calls = len(w.gw.extract)
    assert (await w.ingest()).outcome == "noop"
    assert len(w.gw.extract) == calls  # every half stored, the tables half included: no call


async def test_turning_tables_on_reads_only_the_tables_half_and_is_a_new_reader_version(
    engines: Any, settings: Settings
) -> None:
    w = use(await world(engines, settings), tables=False)
    assert (await w.ingest()).outcome == "ok"
    svc = engines[DbRole.SERVICE]
    same = await run_ingest(w.deps, (await start_rebaseline(svc, Enqueued(), w.source)).run_id)
    assert (same.outcome, same.halt_reason) == ("error", "rebaseline_same_versions")
    before = list(w.gw.extract)
    turn(w, tables=True)
    started = await start_rebaseline(svc, Enqueued(), w.source)
    result = await run_ingest(w.deps, started.run_id)
    assert (
        result.outcome == "ok"
    )  # invariant 3: a new reader version may re-baseline the same bytes
    assert w.gw.extract[len(before) :] == [(1, TABLES), (2, TABLES), (3, TABLES)]  # D4: no re-read
    assert (await w.last_ok())[0] == run_version(cfg(w))


async def test_empty_tables_replies_on_a_pattern_free_document_add_no_row_and_no_cell(
    engines: Any, settings: Settings
) -> None:
    off = use(await world(engines, settings), tables=False)
    on = use(await world(engines, settings), tables=True)
    assert (await off.ingest()).outcome == "ok" and (await on.ingest()).outcome == "ok"
    (_, a), (_, b) = await off.last_ok(), await on.last_ok()
    assert b["rows_verified"] == a["rows_verified"] == 12  # the sections rows only
    assert b["grid_cell_hits"] == 0 and b["rows_written"] == a["rows_written"] == 0
    assert await on.rows() == await off.rows() == []


async def test_an_off_schema_tables_reply_is_not_stored_and_is_read_again_next_time(
    engines: Any, settings: Settings
) -> None:
    w = use(await world(engines, settings), tables=True, off_schema_page=2)
    assert (await w.ingest()).outcome == "ok"
    attempts = settings.reader_read_attempts
    assert tables_calls(w) == sorted([1, 3] + [2] * attempts)  # asked again, as the other halves
    assert [n for n, k, _ in await replies(w) if k == TABLES] == [1, 3]
    _, counts = await w.last_ok()
    assert counts["tables_pages_unread"] == 1 and counts["pages_unread"] == 0
    w.gw.off, calls = None, len(w.gw.extract)
    assert (await w.ingest()).outcome == "noop"
    assert w.gw.extract[calls:] == [(2, TABLES)]  # only the missing half, nothing else
    assert [n for n, k, _ in await replies(w) if k == TABLES] == [1, 2, 3]


async def test_each_half_is_fetched_and_stored_only_under_its_own_kinds_version(
    engines: Any,
) -> None:
    raw, half = raw_hash(uuid4().bytes), {"reading": None, "failure": None, "prompt_version": "p"}
    on = {"sections": "r-a", "legend": "r-a", TABLES: "r-t"}
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await rr.insert_reader_replies(s, raw, "r-a", {(1, TABLES): half})  # under the wrong key
        assert (
            await rr.insert_reader_halves(s, raw, on, {(1, "sections"): half, (2, TABLES): half})
            == 2
        )
        with pytest.raises(ValueError, match="no reader version"):
            await rr.insert_reader_halves(s, raw, {"sections": "r-a"}, {(3, TABLES): half})
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert set(await rr.fetch_reader_halves(s, raw, on)) == {(1, "sections"), (2, TABLES)}
        off = {"sections": "r-a", "legend": "r-a"}
        assert set(await rr.fetch_reader_halves(s, raw, off)) == {(1, "sections")}
        assert set(await rr.fetch_reader_replies(s, raw, "r-t")) == {(2, TABLES)}
