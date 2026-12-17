"""fetch_live_source_rows: the live appetite rows of ONE source, what the switch preview compares against.

A real guide ingested twice under two sources, with SYNTHETIC rows from a stand-in reader ("fictitious
class N", not a claim about the guide): each source sees only its own rows; a row that is not live, or
sits on a chunk that is not live, is left out.
"""

from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.appetite import fetch_live_row_count, fetch_live_source_rows
from core.models.appetite import AppetiteDraft
from tests.g2c_release_helpers import q, x
from tests.ingest_helpers import reader_drafts
from tests.integration.test_reader_ingest import ARCH, world

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _sample() -> None:
    if not ARCH.exists():
        pytest.skip("sample guide not downloaded (ops/fetch_samples.py)")


def _draft(c: Any) -> AppetiteDraft | None:
    if c.chunk_kind != "prose":
        return None
    return AppetiteDraft(
        "BOP", f"fictitious class {c.chunk_hash[:8]}", "target", "Target", 0.9, "x", 1
    )


async def ingested(engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Any:
    reader_drafts(monkeypatch, _draft)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    return w


async def rows_of(engines: Any, source: Any) -> list[dict[str, Any]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await fetch_live_source_rows(s, source)


async def test_a_source_sees_only_its_own_live_rows(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = (
        await ingested(engines, settings, monkeypatch),
        await ingested(engines, settings, monkeypatch),
    )
    got = await rows_of(engines, a.source)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        assert len(got) == await fetch_live_row_count(s, a.source) > 0
    assert set(got[0]) == {"class_label", "lob_code", "appetite", "page_start"}
    mine = {r[0] for r in await q(engines, "SELECT a.appetite_row_id FROM appetite_rows a JOIN "
                                  "chunk_ledger c ON c.chunk_id = a.source_chunk_id "
                                  "WHERE c.source_id = :s", s=b.source)}  # fmt: skip
    assert mine and len(await rows_of(engines, b.source)) == len(mine)


async def test_a_row_not_live_or_on_a_chunk_not_live_is_left_out(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await ingested(engines, settings, monkeypatch)
    before = len(await rows_of(engines, w.source))
    ((row, chunk),) = await q(engines, "SELECT a.appetite_row_id, a.source_chunk_id FROM "
                              "appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
                              "WHERE c.source_id = :s LIMIT 1", s=w.source)  # fmt: skip
    on_chunk = len(
        await q(engines, "SELECT 1 FROM appetite_rows WHERE source_chunk_id = :c", c=chunk)
    )
    await x(
        engines, "UPDATE appetite_rows SET state = 'quarantined' WHERE appetite_row_id = :r", r=row
    )
    assert len(await rows_of(engines, w.source)) == before - 1
    await x(engines, "DELETE FROM vector_store WHERE chunk_id = :c", c=chunk)  # as a retire does
    await x(engines, "UPDATE chunk_ledger SET state = 'retired', retired_at = now() "
             "WHERE chunk_id = :c", c=chunk)  # fmt: skip
    assert len(await rows_of(engines, w.source)) == before - on_chunk
