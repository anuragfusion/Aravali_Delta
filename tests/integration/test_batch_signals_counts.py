"""The five counts printed after a batch, read from the data (ADR 0048). Fictitious ids."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.ops import fetch_batch_signals
from core.models.ids import uuid7
from tests.factories import GLOBAL, make_carrier, make_chain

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


async def test_a_chunk_parked_off_its_slot_is_counted_and_it_must_drain(engines: Any) -> None:
    """A parked chunk (ADR 0049) is live, absent from the reading, waiting for spaced crawls to retire it
    or for a reading to give it a slot back. One that does neither is a leak, so the count is printed
    after every batch like the other escape hatches (owner, 2026-12-10)."""
    before = await counts(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        _, _, parked = await make_chain(s, GLOBAL)
        await make_chain(s, GLOBAL)  # an ordinary live chunk is not counted
        await s.execute(
            text("UPDATE chunk_ledger SET slot_key = slot_key || '#parked:' || chunk_id::text "
                 "WHERE chunk_id = :c"), {"c": parked})  # fmt: skip
    assert (await counts(engines))["parked_chunks"] == before["parked_chunks"] + 1


async def _acronym_row(s: Any, carrier: Any, chunk: Any, prov: str, label: str = "Class A") -> None:
    await s.execute(text("INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB', 't') "
                         "ON CONFLICT DO NOTHING"))  # fmt: skip
    await s.execute(
        text(
            "INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, "
            "class_label, jurisdiction_code, jurisdiction_mode, scope_resolution, appetite, "
            "source_chunk_id, authority_type, authority_rank, state, source_confirmed, provenance) "
            "VALUES (:id, 'GLOBAL', :c, 'TEST_LOB', :label, NULL, 'unknown', 'unknown', "
            "'target', :ch, 'carrier_published', 10, 'live', false, CAST(:p AS jsonb))"
        ),
        {"id": uuid7(), "c": carrier, "ch": chunk, "p": prov, "label": label},
    )


async def test_a_live_row_with_an_unmatched_acronym_mark_is_counted_and_a_retired_one_is_not(
    engines: Any,
) -> None:
    before = await counts(engines)
    mark = (
        '{"unresolved_notes":[{"kind":"row_note_unmatched_acronym","text":"n","target_lob":"PL"}]}'
    )
    other = '{"unresolved_notes":[{"kind":"note_names_another_line","text":"n"}]}'
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        _, _, live = await make_chain(s, GLOBAL)
        _, _, gone = await make_chain(s, GLOBAL)
        _, _, unmarked = await make_chain(s, GLOBAL)
        await _acronym_row(s, carrier, live, mark)
        await _acronym_row(s, carrier, live, mark, "Class B")  # the same note on a second line
        await _acronym_row(s, carrier, gone, mark)
        await _acronym_row(s, carrier, unmarked, other)
        await s.execute(text("UPDATE chunk_ledger SET state = 'retired', retired_at = now() "
                             "WHERE chunk_id = :c AND tenant_id = 'GLOBAL'"), {"c": gone})  # fmt: skip
    after = await counts(engines)
    # one printed note, counted once however many lines it sits on
    assert after["row_note_unmatched_acronym"] == before["row_note_unmatched_acronym"] + 1
