"""All five jurisdiction modes fit an appetite row, and the database refuses the contradictions
(ADR 0028 decision 5, invariant 2). Also the new level and the stored `can_express_decline`."""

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
      jurisdiction_code, jurisdiction_mode, scope_resolution, jurisdiction_exclusions, appetite,
      source_chunk_id, authority_type, authority_rank, state, source_confirmed)
    VALUES (:id, 'GLOBAL', :carrier, 'TEST_LOB', 'Class-1', :jur, :mode, :res,
      CAST(:excl AS text[]), :appetite, :chunk, 'carrier_published', 10, 'live', false)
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
            "id": uuid7(), "carrier": carrier, "jur": None, "mode": "unknown", "res": "unknown",
            "excl": None, "appetite": "target", "chunk": UUID(str(chunk)),
        }  # fmt: skip
        await s.execute(_ROW, params | over)


@pytest.mark.parametrize(
    ("jur", "mode", "res", "excl"),
    [
        ("US-TX", "explicit_inclusion", "expanded", None),
        ("US-TX", "all_except", "expanded", ["US-HI"]),
        ("US-TX", "explicit_exclusion", "expanded", ["US-HI"]),
        (None, "all_except", "blocked_on_reference", ["US-HI"]),
        (None, "explicit_exclusion", "blocked_on_reference", ["US-HI"]),
        (None, "varies_unspecified", "unknown", None),
        (None, "unknown", "unknown", None),
    ],
)
async def test_every_mode_in_the_adr_table_is_stored(
    jur: str | None, mode: str, res: str, excl: list[str] | None, engines: Any
) -> None:
    await _insert(engines, jur=jur, mode=mode, res=res, excl=excl)


@pytest.mark.parametrize(
    ("jur", "mode", "res", "excl"),
    [
        (None, "all_except", "expanded", ["US-HI"]),  # expanded means states are present
        ("US-TX", "all_except", "blocked_on_reference", ["US-HI"]),  # blocked means none are
        ("US-TX", "unknown", "unknown", None),  # unknown never carries a state (invariant 2)
        ("US-TX", "varies_unspecified", "unknown", None),
        (None, "explicit_inclusion", "expanded", None),  # an explicit state must be named
        (None, "unknown", "expanded", None),  # an unknown mode is never "expanded"
        (None, "varies_unspecified", "blocked_on_reference", None),  # nothing can fill it in
        (None, "bogus", "unknown", None),
        (None, "all_except", "bogus", ["US-HI"]),
        (None, "all_except", "blocked_on_reference", None),  # "all except nothing" is "all states"
        ("US-TX", "explicit_exclusion", "expanded", None),
        (None, "all_except", "blocked_on_reference", []),
        (
            "US-TX",
            "explicit_inclusion",
            "blocked_on_reference",
            None,
        ),  # an explicit state is expanded
    ],
)
async def test_the_database_refuses_a_scope_that_contradicts_its_mode(
    jur: str | None, mode: str, res: str, excl: list[str] | None, engines: Any
) -> None:
    with pytest.raises(IntegrityError):
        await _insert(engines, jur=jur, mode=mode, res=res, excl=excl)


async def test_a_row_that_applies_nowhere_is_stored_as_not_applicable(engines: Any) -> None:
    await _insert(engines, appetite="not_applicable", jur="US-TX", mode="explicit_inclusion",
                  res="expanded")  # fmt: skip


async def test_an_unlisted_level_is_still_refused(engines: Any) -> None:
    with pytest.raises(IntegrityError):
        await _insert(engines, appetite="referral")


@pytest.mark.parametrize("value", [True, False, None])
async def test_a_document_stores_whether_it_can_express_a_decline_as_three_states(
    value: bool | None, engines: Any
) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        _, document, _ = await make_chain(s, GLOBAL)
        await s.execute(
            text("UPDATE documents SET can_express_decline = :v WHERE document_id = :d"),
            {"v": value, "d": document},
        )
        got = (
            await s.execute(
                text("SELECT can_express_decline FROM documents WHERE document_id = :d"),
                {"d": document},
            )
        ).scalar_one()
    assert got is value


async def test_a_new_document_starts_unknown_not_false(engines: Any) -> None:
    """Invariant 17: a missing value is NULL, never read as "cannot decline"."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        _, document, _ = await make_chain(s, GLOBAL)
        got = (
            await s.execute(
                text("SELECT can_express_decline FROM documents WHERE document_id = :d"),
                {"d": document},
            )
        ).scalar_one()
    assert got is None
