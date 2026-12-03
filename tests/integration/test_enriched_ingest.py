"""Enrichment output reaches the ledger intact, and a chunk it could not complete never goes live.

Chunk text is obviously synthetic: these tests check that columns are written, not appetite.
"""

from datetime import timedelta
from typing import Any

import pytest

from core.config.settings import Settings
from core.enrichment.deterministic import enrich
from core.enrichment.reference import Context, Reference
from tests.integration.test_ingest_delta import T0, chunk, crawler
from tests.unit.test_jurisdictions import JURS

pytestmark = pytest.mark.integration
REF = Reference(JURS)
T1, T2 = T0 + timedelta(hours=1), T0 + timedelta(hours=2)


async def test_the_enriched_columns_are_written_and_read_back(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    text = "Class A: write in TX and CA. Effective January 1, 2024. NAICS 238160."
    live = enrich(chunk(1, text, page_start=7), REF, Context(country="US"))
    result, _ = await c.run([live])
    assert result.inserted == 1
    (row,) = await c.rows(
        "SELECT state, jurisdiction_mode, jurisdictions, page_start, effective_date,"
        " effective_date_is_inferred, jurisdiction_exclusions, provenance"
        " FROM chunk_ledger WHERE source_id = :s"
    )
    assert row[0] == "live" and row[1] == "explicit_inclusion" and row[2] == ["US-CA", "US-TX"]
    assert row[3] == 7 and str(row[4]) == "2024-01-01" and row[5] is False and row[6] is None
    assert row[7]["class_codes"]["value"] == ["naics:238160"]
    assert "TX and CA" in row[7]["jurisdictions"]["evidence_span"]


async def test_an_unreadable_expansion_is_stored_empty_with_its_expression_and_reason(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    live = enrich(
        chunk(2, "Available in all non-monopolistic states.", page_start=1),
        REF,
        Context(country="US", lob="WC"),
    )
    await c.run([live])
    (row,) = await c.rows(
        "SELECT jurisdiction_mode, cardinality(jurisdictions), jurisdiction_expression,"
        " provenance->'jurisdiction_expansion'->>'value' FROM chunk_ledger WHERE source_id = :s"
    )
    assert row[0] == "all_except" and row[1] == 0
    assert "non-monopolistic" in row[2] and row[3] == "not expanded: reference value not verified"


async def test_a_chunk_enrichment_could_not_complete_is_quarantined_never_live(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    broken = enrich(chunk(3, "Roofing: Preferred.", page_start=None), REF, Context(country="US"))
    await c.run([broken])
    (row,) = await c.rows("SELECT state, quarantine_reason FROM chunk_ledger WHERE source_id = :s")
    assert row == ("quarantined", "enrichment_failed: page_start")


async def test_document_kind_and_conditionality_are_written(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    await c.run(
        [
            chunk(
                4,
                "Roofing: Preferred.",
                page_start=1,
                document_kind="appetite",
                conditionality=True,
            )
        ]
    )
    (row,) = await c.rows(
        "SELECT document_kind, conditionality FROM chunk_ledger WHERE source_id = :s"
    )
    assert row == ("appetite", True)


async def test_a_chunk_that_failed_to_enrich_is_tried_again_when_the_document_changes(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    failed = chunk(5, "Roofing: Preferred.", page_start=1, jurisdiction_mode=None,
                   is_quarantined=True, quarantine_reason="enrichment_failed: classifier")  # fmt: skip
    await c.run([failed])
    assert await c.count("state = 'quarantined'") == 1
    fixed = chunk(5, "Roofing: Preferred.", page_start=1, document_kind="appetite")
    other = chunk(6, "Siding: Preferred.", page_start=1)
    result, _ = await c.run([fixed, other], T1)
    assert result.outcome == "ok"
    assert await c.count("state = 'live'") == 2 and await c.count("state = 'quarantined'") == 0
    (old,) = await c.rows(
        "SELECT state, superseded_by IS NOT NULL FROM chunk_ledger WHERE source_id = :s"
        " AND state = 'retired'"
    )
    assert old == ("retired", True)  # the failed attempt is superseded, never deleted


async def test_a_chunk_quarantined_for_another_reason_is_still_not_inserted_again(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    unreadable = chunk(7, "A table could not be read.", page_start=1, jurisdiction_mode=None,
                       is_quarantined=True, quarantine_reason="unreadable_table: no_legend")  # fmt: skip
    await c.run([unreadable])
    await c.run([unreadable, chunk(8, "Siding: Preferred.", page_start=1)], T1)
    assert await c.count("quarantine_reason LIKE 'unreadable%'") == 1


async def test_a_failure_that_keeps_failing_leaves_one_current_attempt_not_a_pile(
    engines: Any, settings: Settings
) -> None:
    c = await crawler(engines, settings)
    failed = chunk(9, "Roofing: Preferred.", page_start=1, jurisdiction_mode=None,
                   is_quarantined=True, quarantine_reason="enrichment_failed: classifier")  # fmt: skip
    await c.run([failed])
    await c.run([failed, chunk(10, "a", page_start=1)], T1)
    await c.run([failed, chunk(10, "a", page_start=1), chunk(11, "b", page_start=1)], T2)
    assert await c.count("state = 'quarantined' AND quarantine_reason LIKE 'enrichment%'") == 1
