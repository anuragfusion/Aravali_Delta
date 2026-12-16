"""The five counts printed after a batch, read from the data (ADR 0048). Fictitious ids."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.ops import fetch_batch_signals, fetch_reader_empty_pages
from core.hashing.hashes import raw_hash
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


async def _run_with_reader(s: Any, source: Any, outcome: str, counts_json: str | None) -> None:
    """A finished run of a source, as touch_run_result records it (migration 0044)."""
    run = uuid7()
    await s.execute(
        text(
            "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_id, "
            "source_object_key, outcome, created_at) VALUES (:r, 'GLOBAL', 'global-ingest', :t, :s, "
            "'runs/x', 'pending', now())"
        ),
        {"r": run, "t": uuid7(), "s": source},
    )
    await s.execute(
        text(
            "UPDATE ingestion_runs SET outcome = :o, finished_at = clock_timestamp(), "
            "reader_version = CASE WHEN CAST(:c AS jsonb) IS NULL THEN NULL ELSE 'r-test' END, "
            "reader_counts = CAST(:c AS jsonb) WHERE run_id = :r"
        ),
        {"o": outcome, "c": counts_json, "r": run},
    )


async def test_reader_pages_unread_and_rows_no_code_come_from_each_sources_last_ok_run(
    engines: Any,
) -> None:
    """ADR 0052: the run that wrote what a source serves now. An older ok run, a halted one and a run
    whose reader did not open (NULL, never read as 0) are not counted."""
    before = await counts(engines)
    unread = '{"pages_unread": 2, "rows_verified": 5, "rows_written": 0, "rows_no_code": 5}'
    clean = '{"pages_unread": 0, "rows_verified": 3, "rows_written": 3, "rows_no_code": 0}'
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src_a, _, _ = await make_chain(s, GLOBAL)
        src_b, _, _ = await make_chain(s, GLOBAL)
        src_c, _, _ = await make_chain(s, GLOBAL)
        await _run_with_reader(s, src_a, "ok", clean)  # older: replaced by the next
        await _run_with_reader(s, src_a, "ok", unread)
        await _run_with_reader(s, src_b, "ok", clean)
        await _run_with_reader(s, src_b, "halted", unread)  # a halt wrote nothing
        await _run_with_reader(s, src_c, "ok", None)  # the gate did not open
    after = await counts(engines)
    assert after["reader_pages_unread"] == before["reader_pages_unread"] + 1
    assert after["reader_rows_no_code"] == before["reader_rows_no_code"] + 5


async def test_reader_grid_unknown_and_near_misses_come_from_each_sources_last_ok_run(
    engines: Any,
) -> None:
    """ADR 0055 B6, rulings 3 and 4: grid cells left unknown (of them unmeasurable marks) and near
    misses, summed over each source's last ok run; a run from before B6 (no grid key) adds nothing."""
    before = await counts(engines)
    grid = ('{"pages_unread": 0, "rows_verified": 0, "rows_written": 0, "rows_no_code": 0, '
            '"grid_unknown": 4, "grid_unknown_unmeasurable_mark": 3, "grid_near_miss": 2, '
            '"grid_unknown_key_looks_incomplete": 1}')  # fmt: skip
    old = '{"pages_unread": 0, "rows_verified": 1, "rows_written": 1, "rows_no_code": 0}'
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src_a, _, _ = await make_chain(s, GLOBAL)
        src_b, _, _ = await make_chain(s, GLOBAL)
        await _run_with_reader(s, src_a, "ok", grid)
        await _run_with_reader(s, src_a, "halted", grid)  # a halt wrote nothing
        await _run_with_reader(s, src_b, "ok", old)
    after = await counts(engines)
    assert after["reader_grid_unknown"] == before["reader_grid_unknown"] + 4
    assert after["reader_grid_unmeasurable"] == before["reader_grid_unmeasurable"] + 3
    assert after["reader_grid_near_miss"] == before["reader_grid_near_miss"] + 2
    assert after["reader_grid_key_incomplete"] == before["reader_grid_key_incomplete"] + 1  # B8


async def test_a_live_reader_row_is_counted_and_a_pattern_or_retired_one_is_not(
    engines: Any,
) -> None:
    before = await counts(engines)
    reader = '{"extractor": "reader", "reader_version": "r-test"}'
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        _, _, live = await make_chain(s, GLOBAL)
        _, _, gone = await make_chain(s, GLOBAL)
        await _acronym_row(s, carrier, live, reader)
        await _acronym_row(s, carrier, live, "{}", "Class B")  # a pattern row
        await _acronym_row(s, carrier, gone, reader)
        await s.execute(text("UPDATE chunk_ledger SET state = 'retired', retired_at = now() "
                             "WHERE chunk_id = :c AND tenant_id = 'GLOBAL'"), {"c": gone})  # fmt: skip
    assert (await counts(engines))["reader_rows"] == before["reader_rows"] + 1


EMPTY = '{"reading": {"sections": [], "uncertain": []}, "failure": null, "prompt_version": "v"}'
READ = '{"reading": {"sections": [{"heading": null, "classes": []}]}, "failure": null, "prompt_version": "v"}'


async def _page(s: Any, carrier: Any, reply: str | None, row_page: int | None) -> Any:
    """A GLOBAL document whose page 2 sections reply is `reply` (None: none stored), and one live
    pattern row on page `row_page` (None: no row). Returns the source."""
    source, document, chunk = await make_chain(s, GLOBAL)
    raw = raw_hash(uuid7().bytes)
    await s.execute(text("UPDATE documents SET raw_hash = :h WHERE document_id = :d"),
                    {"h": raw, "d": document})  # fmt: skip
    if reply is not None:
        await s.execute(
            text("INSERT INTO reader_replies (raw_hash, page, reader, reader_version, reply) "
                 "VALUES (:h, 2, 'sections', 'r-test', CAST(:j AS jsonb))"), {"h": raw, "j": reply},
        )  # fmt: skip
    if row_page is not None:
        await s.execute(text("UPDATE chunk_ledger SET page_start = :p WHERE chunk_id = :c"),
                        {"p": row_page, "c": chunk})  # fmt: skip
        await _acronym_row(s, carrier, chunk, "{}")
    return source


async def test_reader_empty_with_pattern_rows_counts_only_an_empty_reply_on_a_page_with_rows(
    engines: Any,
) -> None:
    """A page the reader called empty while the pattern path wrote rows there is for a person to look
    at. A reply with sections, an empty reply on a page without rows, and rows with no stored reply
    are not counted."""
    before = await counts(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        missed = await _page(s, carrier, EMPTY, 2)
        await _page(s, carrier, READ, 2)  # the reader read sections there
        await _page(s, carrier, EMPTY, 3)  # rows, but on another page: a cover page is empty
        await _page(s, carrier, EMPTY, None)  # no rows at all
        await _page(s, carrier, None, 2)  # never read
        listed = await fetch_reader_empty_pages(s)
    after = await counts(engines)
    assert after["reader_empty_with_pattern_rows"] == before["reader_empty_with_pattern_rows"] + 1
    assert [(r.page, r.rows) for r in listed if r.source_id == missed] == [(2, 1)]


async def test_a_newer_tables_reply_does_not_hide_an_empty_sections_page(engines: Any) -> None:
    """ADR 0058 D4: the tables half has its own reader version and is stored later. The newest
    version is picked among sections and legend replies only, or every empty page would vanish."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        missed = await _page(s, carrier, EMPTY, 2)
        await s.execute(
            text("INSERT INTO reader_replies (raw_hash, page, reader, reader_version, reply, created_at) "
                 "SELECT d.raw_hash, 2, 'tables', 't-test', '{\"tables\": []}'::jsonb, now() + interval '1 hour' "
                 "FROM documents d WHERE d.source_id = :s"), {"s": missed},
        )  # fmt: skip
        listed = await fetch_reader_empty_pages(s)
    assert [(r.page, r.rows) for r in listed if r.source_id == missed] == [(2, 1)]
