"""The verdict test's read of written rows (core/db/repositories/appetite.fetch_rows_for_verdicts): every
live GLOBAL row, one per (source, page, class, line, wording), its states collapsed into one list, the
printed wording and evidence kept; a retired chunk's rows are not read. Fictitious ids and labels."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.appetite import fetch_rows_for_verdicts, insert_appetite_rows
from tests.factories import GLOBAL, make_carrier, make_chain
from tests.integration.test_appetite_rows_write import _lobs, _new

pytestmark = pytest.mark.integration


async def test_rows_of_one_class_written_for_two_states_read_back_as_one_with_both_states(
    engines: Any,
) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        new = _new(chunk_id, source, "live", jurisdiction_mode="explicit_inclusion",
                   jurisdictions=("US-CA", "US-TX"))  # fmt: skip
        await insert_appetite_rows(s, new, carrier)
        got = [r for r in await fetch_rows_for_verdicts(s) if r["source_id"] == source]
    assert len(got) == 1
    (r,) = got
    assert sorted(r["states"]) == ["US-CA", "US-TX"]
    assert (r["class_label"], r["lob_code"], r["raw_label"]) == ("Class A", "BOP", "Preferred")
    assert r["page_start"] == 1 and r["evidence"] == "Class A: Preferred"


async def test_a_retired_chunks_rows_are_not_read(engines: Any) -> None:
    await _lobs(engines)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        source, _, chunk_id = await make_chain(s, GLOBAL)
        await insert_appetite_rows(s, _new(chunk_id, source, "live"), carrier)
        await s.execute(
            text("UPDATE chunk_ledger SET state='retired', retired_at=now() WHERE chunk_id=:c"),
            {"c": chunk_id},
        )
        got = [r for r in await fetch_rows_for_verdicts(s) if r["source_id"] == source]
    assert got == []
