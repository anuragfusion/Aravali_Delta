"""Migration 0029 and the ingest guard in front of it (owner ruling 2026-12-07): one source per URL per
tenant (a URL fragment never reaches the server, so it is not a different resource), and the same
bytes are never live under two sources of one tenant. Duplicates made every fact a tie; nothing
stopped them. The ingest refusal names the source already holding the bytes, so an operator knows
what to disable. Fictitious names, abstract tables."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import core.ingest as ingest_mod
from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.sources import upsert_source
from core.ingest import run_ingest
from core.models.ids import uuid7
from core.models.runs import Queue
from tests.factories import make_carrier, make_document
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run, table_document

pytestmark = pytest.mark.integration
GLOBAL = "GLOBAL"


async def add_source(engines: Any, url: str | None, tenant: str = GLOBAL) -> Any:
    sid = uuid7()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("INSERT INTO sources_registry (source_id, tenant_id, url, source_type, status)"
                 " VALUES (:s, :t, :u, 'carrier_site', 'active')"),
            {"s": sid, "t": tenant, "u": url},
        )  # fmt: skip
    return sid


def url() -> str:
    return f"https://carrier.example/{uuid4().hex}.pdf"


async def test_two_sources_whose_urls_differ_only_by_fragment_are_refused(engines: Any) -> None:
    u = url()
    await add_source(engines, u)
    with pytest.raises(IntegrityError, match="sources_one_per_url"):
        await add_source(engines, u + "#retry1")
    with pytest.raises(IntegrityError, match="sources_one_per_url"):
        await add_source(engines, u)


async def test_different_urls_and_sources_without_a_url_are_still_allowed(engines: Any) -> None:
    await add_source(engines, url())
    await add_source(engines, url())
    await add_source(engines, None)
    await add_source(engines, None)


async def test_registering_a_url_again_with_a_fragment_returns_the_existing_source(
    engines: Any,
) -> None:
    u = url()
    async with plain_session(engines[DbRole.SERVICE]) as s:
        first, created = await upsert_source(s, GLOBAL, u, "carrier_site", None)
        again, created_again = await upsert_source(s, GLOBAL, u + "#off1", "carrier_site", None)
    assert created and not created_again and again == first


async def test_the_same_bytes_live_under_two_sources_is_refused_by_the_schema(engines: Any) -> None:
    a, b = await add_source(engines, url()), await add_source(engines, url())
    raw = f"raw-{uuid4().hex}"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        d = await make_document(s, GLOBAL, a)
        await s.execute(text("UPDATE documents SET raw_hash = :r WHERE document_id = :d"),
                        {"r": raw, "d": d})  # fmt: skip
    with pytest.raises(IntegrityError, match="documents_one_live_copy"):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            d2 = await make_document(s, GLOBAL, b)
            await s.execute(text("UPDATE documents SET raw_hash = :r WHERE document_id = :d"),
                            {"r": raw, "d": d2})  # fmt: skip


async def test_an_ingest_of_bytes_already_live_elsewhere_is_refused_and_names_the_source(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = f"pdf-{uuid4().hex}".encode()
    monkeypatch.setattr(ingest_mod, "read_pdf", lambda _: table_document(3))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await s.execute(text("UPDATE carriers SET name = :n WHERE carrier_id = :c"),
                        {"n": f"carrier-{uuid4().hex[:6]}", "c": carrier})  # fmt: skip
    first, second = await add_source(engines, url()), await add_source(engines, url())
    for sid in (first, second):
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(text("UPDATE sources_registry SET carrier_id = :c WHERE source_id = :s"),
                            {"c": carrier, "s": sid})  # fmt: skip
    store = MemStore()
    d = deps(engines, settings, Queue.GLOBAL, store, CountingClassifier())
    run1 = await start_run(
        engines, store, tenant=GLOBAL, queue=Queue.GLOBAL, source=first, data=data, salt=False
    )
    assert (await run_ingest(d, run1)).outcome == "ok"
    run2 = await start_run(
        engines, store, tenant=GLOBAL, queue=Queue.GLOBAL, source=second, data=data, salt=False
    )
    result = await run_ingest(d, run2)
    assert result.outcome == "error"
    assert result.halt_reason == f"duplicate_bytes: already live under source {first}"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        stored = await s.scalar(
            text("SELECT count(*) FROM chunk_ledger WHERE source_id = :s"), {"s": second}
        )
    assert stored == 0


async def test_a_disabled_source_does_not_block_its_url_from_being_registered_again(
    engines: Any,
) -> None:
    """A disabled source serves nothing and is not crawled: its URL may live on in a new source
    (the dev duplicates were cleaned this way, then this index was built)."""
    u = url()
    old = await add_source(engines, u + "#old")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE sources_registry SET status = 'disabled' WHERE source_id = :s"), {"s": old}
        )
    await add_source(engines, u)
