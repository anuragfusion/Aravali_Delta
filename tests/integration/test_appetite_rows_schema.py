"""appetite_rows can say "this row's state is not known" without ever expanding it (ADR 0027).

The five general guides name no state. A row-per-state table forced either zero rows or a guessed
state; the schema now stores the row with an empty scope and a mode, and the database refuses the
two ways to get that wrong (invariant 2).
"""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.models.ids import uuid7
from tests.factories import GLOBAL, make_carrier, make_chain

pytestmark = pytest.mark.integration

_ROW = text(
    """
    INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, class_label,
      class_code, jurisdiction_code, jurisdiction_mode, scope_resolution, appetite, source_chunk_id,
      authority_type, authority_rank, state, source_confirmed)
    VALUES (:id, 'GLOBAL', :carrier, 'TEST_LOB', :label, :code, :jur, :mode, :res, 'target', :chunk,
      'carrier_published', 10, 'live', false)
    """
)


async def _insert(engines: Any, **over: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        _, _, chunk = await make_chain(s, GLOBAL)
        await s.execute(
            text(
                "INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB', 't') ON CONFLICT DO NOTHING"
            )
        )
        params: dict[str, Any] = {
            "id": uuid7(), "carrier": carrier, "label": "Pharmacies", "code": None,
            "jur": None, "mode": "unknown", "chunk": UUID(str(chunk)),
        }  # fmt: skip
        params |= over
        # migration 0023: the resolution a mode of these three kinds implies (the new CHECK ties them)
        params["res"] = "expanded" if params["mode"] == "explicit_inclusion" else "unknown"
        await s.execute(_ROW, params)


async def test_a_row_with_an_unknown_state_is_stored_with_no_state(engines: Any) -> None:
    await _insert(engines, jur=None, mode="unknown")
    await _insert(engines, jur=None, mode="varies_unspecified")


async def test_a_named_state_with_an_explicit_mode_is_stored(engines: Any) -> None:
    await _insert(engines, jur="US-TX", mode="explicit_inclusion")


@pytest.mark.parametrize(
    ("jur", "mode"),
    [
        ("US-TX", "unknown"),  # an unknown mode may never carry a state (invariant 2)
        ("US-TX", "varies_unspecified"),
        (None, "explicit_inclusion"),  # an explicit state must be named
    ],
)
async def test_the_database_refuses_a_state_that_contradicts_the_mode(
    jur: str | None, mode: str, engines: Any
) -> None:
    with pytest.raises(IntegrityError):
        await _insert(engines, jur=jur, mode=mode)


async def test_a_row_must_name_its_class_by_label_or_by_code(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        await _insert(engines, label=None, code=None, jur="US-TX", mode="explicit_inclusion")
    await _insert(engines, label=None, code="238160", jur="US-TX", mode="explicit_inclusion")
