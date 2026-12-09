"""The rows guard (ADR 0048): a document that had rows and now reads none HALTS and stores nothing;
rows fallen under the ratio go through and are recorded; every document records what it read
(`shapes`) and how many rows it yielded (`row_count`). Synthetic text only ("rule 3")."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from core.chunking.shape import PageShape
from core.config.settings import Settings
from core.hashing.delta import DeltaConfig
from core.hashing.rows_fell import check_rows_halt
from core.models.appetite import AppetiteDraft
from core.models.ingest import HaltForReview, IncomingChunk
from tests.integration.test_ingest_delta import T0, chunk, crawler

pytestmark = pytest.mark.integration
DAY = timedelta(days=1)


def draft(i: int) -> AppetiteDraft:
    return AppetiteDraft("BOP", f"class {i}", "target", "Target", 0.9, f"rule {i}", 1)


def with_rows(n_chunks: int = 3, rows_each: int = 2) -> list[IncomingChunk]:
    return [chunk(i, appetite=tuple(draft(j) for j in range(rows_each))) for i in range(n_chunks)]


def without_rows(chunks: list[IncomingChunk]) -> list[IncomingChunk]:
    return [replace(c, appetite=()) for c in chunks]


def with_fewer_rows(chunks: list[IncomingChunk], keep: int) -> list[IncomingChunk]:
    return [replace(c, appetite=c.appetite[:keep]) for c in chunks]


async def row_count(c: Any) -> list[Any]:
    return await c.rows(
        "SELECT row_count, shapes FROM documents WHERE source_id = :s ORDER BY revision"
    )


async def test_a_new_revision_that_reads_no_rows_from_a_document_that_had_rows_halts(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = with_rows()
    assert (await c.run(base, raw="v1"))[0].outcome == "ok"
    res, _ = await c.run(without_rows(base), T0 + DAY, raw="v2", body="v2")
    assert res.outcome == "halted" and "rows_vanished" in (res.halt_reason or "")
    assert len(await row_count(c)) == 1  # the halted run wrote no document
    (src,) = await c.rows("SELECT status FROM sources_registry WHERE source_id = :s")
    assert src.status == "halted"


async def test_a_rebaseline_that_reads_no_rows_from_a_source_with_rows_halts(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = with_rows()
    await c.run(base, raw="same")
    res, _ = await c.run(without_rows(base), T0 + DAY, raw="same", version="p2", rebaseline=True)
    assert res.outcome == "halted" and "rows_vanished" in (res.halt_reason or "")
    assert (await row_count(c))[0].row_count == 6  # what the document yielded is not overwritten


async def test_a_document_that_never_had_rows_is_not_halted_for_having_none(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run([chunk(i) for i in range(3)], raw="v1")
    res, _ = await c.run([chunk(i) for i in range(3)], T0 + DAY, raw="v2", body="v2")
    assert res.outcome == "ok"
    assert [r.row_count for r in await row_count(c)] == [0, 0]


async def test_rows_that_fell_under_the_ratio_go_through_and_are_recorded(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = with_rows(3, 4)
    await c.run(base, raw="v1")
    res, _ = await c.run(with_fewer_rows(base, 1), T0 + DAY, raw="v2", body="v2")
    assert res.outcome == "ok"  # a flag, not a halt (ops shows it)
    assert [r.row_count for r in await row_count(c)] == [12, 3]


async def test_a_document_records_what_it_read_and_how_many_rows_it_yielded(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    shapes = (PageShape(1, "none", None), PageShape(2, "matrix", "matrix"))
    await c.run(with_rows(), raw="v1", shapes=shapes)
    (row,) = await row_count(c)
    assert row.row_count == 6
    assert row.shapes == [
        {"page": 1, "shape": "none", "reader": None},
        {"page": 2, "shape": "matrix", "reader": "matrix"},
    ]


async def test_a_rebaseline_updates_shapes_and_row_count_and_nothing_else(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    base = with_rows()
    await c.run(base, raw="same", shapes=(PageShape(1, "none", None),))
    (before,) = await c.rows("SELECT document_id, revision FROM documents WHERE source_id = :s")
    res, _ = await c.run(
        with_fewer_rows(base, 1), T0 + DAY, raw="same", version="p2", rebaseline=True,
        shapes=(PageShape(1, "class_list", "class_list"),),
    )  # fmt: skip
    assert res.outcome == "ok"
    (after,) = await c.rows(
        "SELECT document_id, revision, row_count, shapes FROM documents WHERE source_id = :s"
    )
    assert (after.document_id, after.revision) == (before.document_id, before.revision)
    assert after.row_count == 3
    assert after.shapes == [{"page": 1, "shape": "class_list", "reader": "class_list"}]


def test_the_rows_halt_ignores_the_release_override() -> None:
    """A release lifts the 30% fraction only (invariant 3). A guide with no class in it is not a
    guide: the reader broke, and a person cannot approve that away by releasing a volume halt."""
    cfg = DeltaConfig(0.3, 20, True)
    assert cfg.override_halt
    with pytest.raises(HaltForReview, match="rows_vanished"):
        check_rows_halt(prev=12, now=0, ratio=0.5)
    check_rows_halt(prev=12, now=7, ratio=0.5)  # a drop is a flag, never a halt
    check_rows_halt(prev=None, now=0, ratio=0.5)  # a first ingest is flagged by ops, not halted
