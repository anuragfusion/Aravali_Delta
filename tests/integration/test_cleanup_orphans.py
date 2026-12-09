"""Dev cleanup of retry orphans (owner 2026-12-09): an enrichment-failed chunk on a disabled source is
RETIRED (the row stays, nothing is deleted: invariants 4 and 5); one on an active source is not touched,
a retry will take it. Fictitious ids."""

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from ops.cleanup_dev_duplicates import _retire_orphans
from tests.factories import GLOBAL, make_chain

pytestmark = pytest.mark.integration


async def _quarantine(s: Any, chunk: Any, source: Any, status: str) -> None:
    await s.execute(text("UPDATE sources_registry SET status = :t WHERE source_id = :s"),
                    {"t": status, "s": source})  # fmt: skip
    await s.execute(
        text(
            "UPDATE chunk_ledger SET state = 'quarantined', "
            "quarantine_reason = 'enrichment_failed: test' WHERE chunk_id = :c"
        ),
        {"c": chunk},
    )


async def _state(s: Any, chunk: Any) -> tuple[str, Any]:
    row = (await s.execute(text("SELECT state, retired_at FROM chunk_ledger WHERE chunk_id = :c"),
                           {"c": chunk})).one()  # fmt: skip
    return row.state, row.retired_at


async def test_a_failed_chunk_on_a_disabled_source_is_retired_not_deleted_and_an_active_one_is_not(
    engines: Any,
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        src_off, _, off = await make_chain(s, GLOBAL)
        src_on, _, on = await make_chain(s, GLOBAL)
        await _quarantine(s, off, src_off, "disabled")
        await _quarantine(s, on, src_on, "active")
        retired = await _retire_orphans(s, datetime.now(UTC))
        assert retired >= 1
        assert (await _state(s, off))[0] == "retired" and (await _state(s, off))[1] is not None
        assert (await _state(s, on))[0] == "quarantined"
