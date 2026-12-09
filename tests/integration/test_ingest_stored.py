"""Ingest from bytes the fetcher already stored (ops/ingest_stored.py, owner 2026-12-09): a run starts
from the stored key and nothing is fetched again; a source with a run on that key is not run twice;
a busy source is refused. Fictitious hosts; the bytes are a minimal PDF header."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.crawl import fetch_stored_unrun, insert_crawl_attempt
from core.ingest_trigger import start_run_from_key, store_global_pdf
from core.models.runs import TriggerError
from tests.conftest import build_settings
from tests.integration.test_fetch_sources import Keeper
from tests.integration.test_source_fetch_state import add

pytestmark = pytest.mark.integration
PDF = b"%PDF-1.7\n" + b"0" * 50
NOW = datetime(2026, 12, 9, tzinfo=UTC)


async def stored(engines: Any, carrier: str) -> tuple[UUID, str]:
    sid = await add(engines, carrier, "active")
    key = await store_global_pdf(Keeper(), build_settings(), sid, PDF)
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await insert_crawl_attempt(s, sid, "fetched_stored", NOW, len(PDF), key)
    return sid, key


async def test_stored_bytes_are_ingested_from_the_key_and_never_fetched_again(engines: Any) -> None:
    carrier = "carrier-stored-1"
    sid, key = await stored(engines, carrier)
    queued: list[UUID] = []

    async def enqueue(run_id: UUID, queue: Any) -> None:
        queued.append(run_id)

    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await fetch_stored_unrun(s, carrier) == [(sid, key)]
    run = await start_run_from_key(engines[DbRole.GLOBAL], enqueue, sid, key)
    assert queued == [run.run_id] and run.source_id == sid
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        assert await fetch_stored_unrun(s, carrier) == []  # a run on that key: not run twice


async def test_a_source_with_a_run_open_is_refused_not_run_twice(engines: Any) -> None:
    sid, key = await stored(engines, "carrier-stored-2")

    async def enqueue(run_id: UUID, queue: Any) -> None:
        return None

    await start_run_from_key(engines[DbRole.GLOBAL], enqueue, sid, key)
    with pytest.raises(TriggerError) as refused:
        await start_run_from_key(engines[DbRole.GLOBAL], enqueue, sid, key)
    assert refused.value.code == "source_busy"


async def test_a_pdf_that_is_not_a_pdf_is_never_stored() -> None:
    store = Keeper()
    with pytest.raises(TriggerError) as refused:
        await store_global_pdf(store, build_settings(), UUID(int=1), b"<html>log in</html>")
    assert refused.value.code == "not_pdf" and store.kept == {}


async def test_an_attempt_that_stored_nothing_is_not_taken_up(engines: Any) -> None:
    carrier = "carrier-stored-3"
    sid = await add(engines, carrier, "active")
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        await insert_crawl_attempt(s, sid, "blocked", NOW, None)
        assert await fetch_stored_unrun(s, carrier) == []
