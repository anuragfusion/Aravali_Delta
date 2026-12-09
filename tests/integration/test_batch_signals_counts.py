"""The five counts printed after a batch, read from the data (ADR 0048). Fictitious ids."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.ops import fetch_batch_signals
from tests.factories import GLOBAL, make_chain

pytestmark = pytest.mark.integration
RATIO = 0.5


async def counts(engines: Any) -> dict[str, int]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await fetch_batch_signals(s, RATIO)


async def test_a_document_with_a_none_page_is_counted_and_one_without_shapes_is_unrecorded(
    engines: Any,
) -> None:
    before = await counts(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        none_doc = (await make_chain(s, GLOBAL))[1]
        await make_chain(s, GLOBAL)  # shapes NULL: written before the record existed
        ok_doc = (await make_chain(s, GLOBAL))[1]
        shapes = '[{"page":1,"shape":"none","reader":null}]'
        await s.execute(text("UPDATE documents SET shapes = CAST(:j AS jsonb) WHERE document_id = :d"),
                        {"j": shapes, "d": none_doc})  # fmt: skip
        await s.execute(text("UPDATE documents SET shapes = CAST(:j AS jsonb) WHERE document_id = :d"),
                        {"j": '[{"page":1,"shape":"matrix","reader":"matrix"}]', "d": ok_doc})  # fmt: skip
    after = await counts(engines)
    assert after["shapes_none"] == before["shapes_none"] + 1
    assert after["shapes_unrecorded"] == before["shapes_unrecorded"] + 1  # NULL is not none


async def test_every_signal_is_present_in_the_counts(engines: Any) -> None:
    from ops.batch_signals import SIGNALS

    assert set(await counts(engines)) == set(SIGNALS)


async def _fail_enrichment(s: Any, chunk: Any, source: Any, status: str) -> None:
    await s.execute(text("UPDATE sources_registry SET status = :t WHERE source_id = :s"),
                    {"t": status, "s": source})  # fmt: skip
    await s.execute(
        text(
            "UPDATE chunk_ledger SET state = 'quarantined', "
            "quarantine_reason = 'enrichment_failed: test' WHERE chunk_id = :c"
        ),
        {"c": chunk},
    )


async def test_a_failed_enrichment_on_a_disabled_source_is_a_retry_orphan_and_on_an_active_one_is_not(
    engines: Any,
) -> None:
    """The retry cron skips a disabled source for ever (65 chunks on 2026-12-09): that wait is a gap."""
    before = await counts(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src_off, _, chunk_off = await make_chain(s, GLOBAL)
        src_on, _, chunk_on = await make_chain(s, GLOBAL)
        await _fail_enrichment(s, chunk_off, src_off, "disabled")
        await _fail_enrichment(s, chunk_on, src_on, "active")
    after = await counts(engines)
    assert after["retry_orphans"] == before["retry_orphans"] + 1
