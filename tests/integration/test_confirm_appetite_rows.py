"""Confirming a level-2 chunk makes ITS appetite rows live in the same transaction (invariant 19,
migration 0024). Before this, the chunk went live and its rows stayed quarantined: a silent gap.
Ids and labels are fictitious."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.models.ids import uuid7
from tests.factories import make_carrier
from tests.integration.test_vector_writer_sql import confirm, pending

pytestmark = pytest.mark.integration


async def add_row(
    engines: Any, tenant: str, chunk: UUID, label: str, confirmed: bool = False
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await s.execute(
            text(
                "INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB', 't') ON CONFLICT DO NOTHING"
            )
        )
        await s.execute(
            text(
                """INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code,
                  class_label, jurisdiction_mode, scope_resolution, appetite, source_chunk_id,
                  authority_type, authority_rank, state, source_confirmed)
                VALUES (:id, :t, :car, 'TEST_LOB', :label, 'unknown', 'unknown', 'target', :chunk,
                  'carrier_to_agency', 50, :state, :confirmed)"""
            ),
            {
                "id": uuid7(),
                "t": tenant,
                "car": carrier,
                "label": label,
                "chunk": chunk,
                "state": "live" if confirmed else "quarantined",
                "confirmed": confirmed,
            },
        )


async def rows(engines: Any, tenant: str) -> dict[str, tuple[str, bool]]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = await s.execute(
            text(
                "SELECT class_label, state, source_confirmed FROM appetite_rows WHERE tenant_id = :t"
            ),
            {"t": tenant},
        )
    return {r[0]: (r[1], r[2]) for r in got}


async def test_confirming_a_chunk_takes_its_own_rows_live_and_no_others(engines: Any) -> None:
    tenant, _, old, new = await pending(engines)
    await add_row(engines, tenant, new, "from-the-confirmed-chunk")
    await add_row(engines, tenant, old, "from-another-chunk", confirmed=True)
    assert await confirm(engines, tenant, new) == "ok"
    got = await rows(engines, tenant)
    assert got["from-the-confirmed-chunk"] == ("live", True)
    assert got["from-another-chunk"] == ("live", True)  # untouched


async def test_a_confirm_that_fails_leaves_the_rows_quarantined(engines: Any) -> None:
    tenant, _, _, new = await pending(engines)
    await add_row(engines, tenant, new, "waiting")
    assert await confirm(engines, tenant, new, vec=None) == "no_vector"
    assert (await rows(engines, tenant))["waiting"] == ("quarantined", False)
