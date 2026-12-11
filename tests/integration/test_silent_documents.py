"""fetch_silent_documents: live GLOBAL documents with no live appetite row. Synthetic data."""

from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories.documents import fetch_silent_documents
from core.models.ids import uuid7
from tests.factories import GLOBAL, make_carrier, make_chain

pytestmark = pytest.mark.integration


async def test_only_the_document_with_no_live_appetite_row_is_silent(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await s.execute(
            text(
                "INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB', 't') "
                "ON CONFLICT DO NOTHING"
            )
        )
        _, speaks, chunk = await make_chain(s, GLOBAL)
        _, silent, _ = await make_chain(s, GLOBAL)
        await s.execute(
            text(
                "INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, "
                "class_label, jurisdiction_code, jurisdiction_mode, scope_resolution, appetite, "
                "source_chunk_id, authority_type, authority_rank, state, source_confirmed) "
                "VALUES (:id, 'GLOBAL', :c, 'TEST_LOB', 'Class A', NULL, 'unknown', 'unknown', "
                "'target', :ch, 'carrier_published', 10, 'live', false)"
            ),
            {"id": uuid7(), "c": carrier, "ch": chunk},
        )
        found = await fetch_silent_documents(s)
    assert silent in found and speaks not in found
    assert found == sorted(found)


async def test_a_row_whose_chunk_retired_does_not_make_its_document_speak(engines: Any) -> None:
    """ADR 0029: an appetite row stays `live` after its chunk retires; that is not the document."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await make_carrier(s)
        await s.execute(
            text(
                "INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB', 't') "
                "ON CONFLICT DO NOTHING"
            )
        )
        _, doc, chunk = await make_chain(s, GLOBAL)
        await s.execute(
            text(
                "INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code, "
                "class_label, jurisdiction_code, jurisdiction_mode, scope_resolution, appetite, "
                "source_chunk_id, authority_type, authority_rank, state, source_confirmed) "
                "VALUES (:id, 'GLOBAL', :c, 'TEST_LOB', 'Class A', NULL, 'unknown', 'unknown', "
                "'target', :ch, 'carrier_published', 10, 'live', false)"
            ),
            {"id": uuid7(), "c": carrier, "ch": chunk},
        )
        await s.execute(
            text(
                "UPDATE chunk_ledger SET state = 'retired', retired_at = now() "
                "WHERE chunk_id = :ch AND tenant_id = 'GLOBAL'"
            ),
            {"ch": chunk},
        )
        found = await fetch_silent_documents(s)
    assert doc in found
