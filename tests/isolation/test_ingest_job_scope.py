"""The ingest job fails closed on scope, in each direction on its own (docs/13). NEVER DELETED.

A run row names its queue and tenant; the worker that picks it up must match, or nothing happens:
no read of the document, no model call, no write.
"""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.ingest import run_ingest
from core.models.runs import Queue, ScopeError
from tests.factories import make_carrier, make_source, make_tenant
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run

pytestmark = pytest.mark.isolation
GLOBAL = "GLOBAL"


async def nothing_happened(
    engines: Any, store: MemStore, gw: CountingClassifier, run: Any, source: Any
) -> None:
    assert store.calls == [] and gw.embed_calls == []
    async with plain_session(engines[DbRole.SERVICE]) as s:
        n = await s.scalar(
            text("SELECT count(*) FROM chunk_ledger WHERE source_id = :s"), {"s": source}
        )
        outcome = await s.scalar(
            text("SELECT outcome FROM ingestion_runs WHERE run_id = :r"), {"r": run}
        )
    assert n == 0 and outcome == "pending"


async def test_a_global_run_picked_up_by_the_tenant_worker_does_nothing(
    engines: Any, settings: Settings
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL, "carrier_site", await make_carrier(s))
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=GLOBAL, queue=Queue.GLOBAL, source=source)
    with pytest.raises(ScopeError):
        await run_ingest(deps(engines, settings, Queue.TENANT, store, gw), run)
    await nothing_happened(engines, store, gw, run, source)


async def test_a_tenant_run_picked_up_by_the_global_worker_does_nothing(
    engines: Any, settings: Settings
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        tenant = await make_tenant(s)
        source = await make_source(s, tenant, "email")
    store, gw = MemStore(), CountingClassifier()
    run = await start_run(engines, store, tenant=tenant, queue=Queue.TENANT, source=source)
    with pytest.raises(ScopeError):
        await run_ingest(deps(engines, settings, Queue.GLOBAL, store, gw), run)
    await nothing_happened(engines, store, gw, run, source)


async def test_an_unknown_run_id_is_a_scope_error_not_a_guess(
    engines: Any, settings: Settings
) -> None:
    from uuid import uuid4

    with pytest.raises(ScopeError):
        await run_ingest(
            deps(engines, settings, Queue.TENANT, MemStore(), CountingClassifier()), uuid4()
        )


async def test_a_run_cannot_even_be_created_for_another_tenants_source(engines: Any) -> None:
    """The schema refuses it (a foreign key on source and tenant), before any worker could see it."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        mine, theirs = await make_tenant(s), await make_tenant(s)
        their_source = await make_source(s, theirs, "email")
    with pytest.raises(IntegrityError):
        await start_run(engines, MemStore(), tenant=mine, queue=Queue.TENANT, source=their_source)


async def test_a_tenant_run_can_only_read_its_own_prefix_in_the_object_store(
    engines: Any, settings: Settings
) -> None:
    """The store is asked with the RUN's tenant, so a key naming another tenant's object is not found."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        mine, theirs = await make_tenant(s), await make_tenant(s)
        source = await make_source(s, mine, "email")
    store, gw = MemStore(), CountingClassifier()
    await store.put(theirs, "uploads/secret.pdf", b"theirs")
    run = await start_run(engines, store, tenant=mine, queue=Queue.TENANT, source=source)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "UPDATE ingestion_runs SET source_object_key = 'uploads/secret.pdf' WHERE run_id = :r"
            ),
            {"r": run},
        )
    with pytest.raises(
        KeyError
    ):  # nothing under mine/uploads/secret.pdf, and theirs is never tried
        await run_ingest(deps(engines, settings, Queue.TENANT, store, gw), run)
