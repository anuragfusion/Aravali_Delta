"""A chunk quarantined `unreadable_table` has no retry and no queue: nothing re-reads it and nobody is
asked to look (28 on dev, owner 2026-12-09: a quarantine nobody looks at is a delete by the long way).
So its source is `review`, with the chunk counted. A quarantine that still has a retry coming is not:
the retry is its queue. One `awaiting_human_confirmation` case is deliberately not here: its row would sit in
the chunk review queue for the rest of the run and fail the review tests that count that queue. Fictitious ids."""

from typing import Any
from uuid import UUID

import pytest

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.ops import fetch_ops_rows
from tests.factories import GLOBAL, make_chunk, make_document, make_source

pytestmark = pytest.mark.integration


async def quarantined(engines: Any, reason: str, **over: Any) -> tuple[UUID, dict[str, Any]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        source = await make_source(s, GLOBAL)
        doc = await make_document(s, GLOBAL, source)
        await make_chunk(
            s, GLOBAL, source, doc, state="quarantined", quarantine_reason=reason, **over
        )
        rows = await fetch_ops_rows(s, None, 1000, 0, 0.5)
    (row,) = [r for r in rows if r["source_id"] == source]
    return source, row


async def test_a_chunk_quarantined_unreadable_table_puts_its_source_in_review(engines: Any) -> None:
    _, row = await quarantined(engines, "unreadable_table: marks_without_table")
    assert row["health"] == "review" and row["review_chunks"] == 1


async def test_a_quarantine_with_a_retry_still_to_come_is_not_review(engines: Any) -> None:
    _, row = await quarantined(engines, "enrichment_failed: classifier")
    assert row["health"] != "review" and row["review_chunks"] == 0
