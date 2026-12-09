"""One (class, line, state) answered two ways by live statements is shown in the ops view (owner
2026-12-09). Fictitious ids and labels. The detector exists at zero so the first one is known at once."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.appetite import insert_appetite_rows
from core.db.repositories.ops import fetch_appetite_conflicts
from tests.factories import GLOBAL, make_carrier, make_chain
from tests.integration.test_appetite_rows_write import DRAFT, _lobs, _new

pytestmark = pytest.mark.integration


async def _row(s: Any, carrier: UUID, appetite: str, state: str = "live", **over: Any) -> UUID:
    source, _, chunk_id = await make_chain(s, GLOBAL)
    new = _new(chunk_id, source, state, jurisdiction_mode="explicit_inclusion",
               jurisdictions=("US-TX",))  # fmt: skip
    new = replace(
        new, chunk=replace(new.chunk, appetite=(replace(DRAFT, appetite=appetite, **over),))
    )
    await insert_appetite_rows(s, new, carrier)
    return chunk_id


async def _mine(s: Any, carrier: UUID) -> list[Any]:
    return [c for c in await fetch_appetite_conflicts(s) if c["carrier_id"] == carrier]


async def test_two_live_statements_that_differ_for_one_state_are_a_conflict(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await _row(s, carrier, "target")
        await _row(s, carrier, "declined")
        (c,) = await _mine(s, carrier)
    assert (c["lob_code"], c["jurisdiction_code"], c["appetites"]) == (
        "BOP",
        "US-TX",
        ["declined", "target"],
    )


async def test_two_live_statements_that_agree_are_not(engines: Any) -> None:
    """A class a PDF prints twice, same appetite, is two statements and one answer."""
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await _row(s, carrier, "target")
        await _row(s, carrier, "target")
        assert await _mine(s, carrier) == []


async def test_a_retired_chunks_row_is_not_a_conflict(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await _row(s, carrier, "target")
        old = await _row(s, carrier, "declined")
        await s.execute(
            text("UPDATE chunk_ledger SET state='retired', retired_at=now() WHERE chunk_id=:c"),
            {"c": old},
        )
        assert await _mine(s, carrier) == []


async def test_a_class_with_another_label_or_line_is_another_question(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await _row(s, carrier, "target")
        await _row(s, carrier, "declined", class_label="Class B")
        await _row(s, carrier, "declined", lob_code="WC")
        assert await _mine(s, carrier) == []
