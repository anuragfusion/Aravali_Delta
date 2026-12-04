"""The structured path: appetite rows answer "does X write Y in Z" from SQL alone (PLAN D2 'done
when', docs/06 route). Real Postgres, row-level security as the app role. Labels are fictitious."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.models.context import TenantContext
from core.models.ids import uuid7
from core.retrieval.route import StructuredQuery, answer_structured
from tests.factories import GLOBAL, make_carrier, make_chain, make_tenant

pytestmark = pytest.mark.integration

LABEL = "Fictitious widget makers"


async def put(  # noqa: PLR0913 - a test builder
    engines: Any, who: str, carrier: UUID, *, label: str = LABEL, jur: str | None = "US-TX",
    appetite: str = "target", state: str = "live", chunk_state: str | None = None,
    mode: str | None = None, res: str | None = None, excl: list[str] | None = None,
    chunk: UUID | None = None,
) -> UUID:  # fmt: skip
    is_global = who == GLOBAL
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO lines_of_business (lob_code, name) VALUES ('TEST_LOB','t') "
                "ON CONFLICT DO NOTHING"
            )
        )
        if chunk is None:
            _, _, chunk = await make_chain(s, who)
        if chunk_state:
            await s.execute(
                text("UPDATE chunk_ledger SET state = :st, retired_at = now() WHERE chunk_id = :c"),
                {"st": chunk_state, "c": chunk},
            )
        mode = mode or ("explicit_inclusion" if jur else "unknown")
        res = res or ("expanded" if jur else "unknown")
        await s.execute(
            text(
                """INSERT INTO appetite_rows (appetite_row_id, tenant_id, carrier_id, lob_code,
                  class_label, jurisdiction_code, jurisdiction_mode, scope_resolution,
                  jurisdiction_exclusions, appetite, source_chunk_id, authority_type, authority_rank, state, source_confirmed)
                VALUES (:id, :t, :car, 'TEST_LOB', :label, :jur, :mode, :res, CAST(:excl AS text[]), :ap, :chunk,
                  :auth, :rank, :state, :conf)"""
            ),
            {
                "id": uuid7(), "t": who, "car": carrier, "label": label, "jur": jur, "mode": mode,
                "res": res, "excl": excl, "ap": appetite, "chunk": chunk,
                "auth": "carrier_published" if is_global else "carrier_to_agency",
                "rank": 10 if is_global else 50, "state": state, "conf": not is_global,
            },
        )  # fmt: skip
    return chunk  # type: ignore[no-any-return]


async def ask(engines: Any, tenant: str, carrier: UUID, **kw: Any) -> Any:
    q = StructuredQuery(carrier, kw.pop("label", LABEL), **kw)
    return await answer_structured(engines[DbRole.API], TenantContext(tenant), q)


async def two_tenants(engines: Any) -> tuple[UUID, str, str]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_carrier(s), await make_tenant(s), await make_tenant(s)


async def test_a_tenant_sees_global_rows_and_its_own_but_never_another_tenants(
    engines: Any,
) -> None:
    car, a, b = await two_tenants(engines)
    g = await put(engines, GLOBAL, car)
    mine = await put(engines, a, car, appetite="declined")
    theirs = await put(engines, b, car, appetite="restricted")
    seen = {
        r.source_chunk_id for r in (await ask(engines, a, car, jurisdictions=("US-TX",))).matched
    }
    assert seen == {g, mine} and theirs not in seen
    assert {r.scope for r in (await ask(engines, a, car)).matched} == {"global", "tenant"}


async def test_a_state_filter_matches_only_rows_that_name_that_state(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    tx = await put(engines, GLOBAL, car, jur="US-TX")
    await put(engines, GLOBAL, car, jur="US-CA")
    none = await put(engines, GLOBAL, car, jur=None)  # the guide names no state (invariant 2)
    ans = await ask(engines, a, car, jurisdictions=("US-TX",))
    assert [r.source_chunk_id for r in ans.matched] == [tx]
    assert [r.source_chunk_id for r in ans.unscoped] == [none]  # reported, never matched
    assert ans.established


async def test_with_no_state_filter_every_row_for_the_class_comes_back(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, jur="US-TX")
    await put(engines, GLOBAL, car, jur=None)
    assert len((await ask(engines, a, car)).matched) == 2


async def test_a_quarantined_row_and_a_row_on_a_retired_chunk_are_never_served(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, a, car, state="quarantined")
    await put(engines, GLOBAL, car, chunk_state="retired")
    ans = await ask(engines, a, car)
    assert ans.matched == () and not ans.established and ans.needs_semantic


async def test_no_row_is_a_gap_never_a_decline(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, label="A different class")
    ans = await ask(engines, a, car)
    assert ans.matched == () and ans.unscoped == ()  # nothing invented for a class never listed


async def test_the_label_match_ignores_case_and_spacing_but_is_not_fuzzy(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car)
    assert (await ask(engines, a, car, label="  fictitious   WIDGET makers")).established
    assert not (await ask(engines, a, car, label="Fictitious widget")).established


async def test_every_row_carries_its_citation_and_says_placement_was_not_checked(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    chunk = await put(engines, GLOBAL, car)
    (row,) = (await ask(engines, a, car)).matched
    assert row.source_chunk_id == chunk and row.document_id is not None  # invariant 11
    assert (
        row.authority_type == "carrier_published"
        and (row.licence_status, row.appointment_status) == ("not_evaluated",) * 2
    )


async def test_a_tenant_with_no_group_never_gets_another_tenants_rows_even_when_asked_for_them(
    engines: Any,
) -> None:
    """Invariant 15: no group sharing exists, so the default is off; nothing in the query can widen it."""
    car, a, b = await two_tenants(engines)
    theirs = await put(engines, b, car)
    ans = await ask(engines, a, car)
    assert theirs not in {r.source_chunk_id for r in ans.matched + ans.unscoped}


async def test_a_state_the_guide_carves_out_is_reported_as_excluded_not_as_a_gap(
    engines: Any,
) -> None:
    """ "All states except TX" is stored as one row per state left. Asking about TX finds no TX row,
    but the guide DID say something about TX: it must come back as an exception, once."""
    car, a, _ = await two_tenants(engines)
    one = await put(engines, GLOBAL, car, jur="US-CA", mode="all_except", excl=["US-TX"])
    await put(engines, GLOBAL, car, jur="US-NY", mode="all_except", excl=["US-TX"], chunk=one)
    ans = await ask(engines, a, car, jurisdictions=("US-TX",))
    assert ans.matched == () and not ans.established and ans.needs_semantic
    assert len(ans.excluded) == 1  # one statement, not one per remaining state
    assert ans.excluded[0].jurisdiction_exclusions == ("US-TX",)
    assert ans.excluded[0].jurisdiction_mode == "all_except"
    assert (await ask(engines, a, car, jurisdictions=("US-CA",))).established


async def test_a_blocked_exclusion_names_its_state_instead_of_looking_like_no_state(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    await put(
        engines, GLOBAL, car, jur=None, mode="all_except", res="blocked_on_reference",
        excl=["US-TX"],
    )  # fmt: skip
    tx = await ask(engines, a, car, jurisdictions=("US-TX",))
    assert len(tx.excluded) == 1 and tx.unscoped == ()
    ca = await ask(engines, a, car, jurisdictions=("US-CA",))  # not carved out, not expanded either
    assert ca.excluded == () and len(ca.unscoped) == 1 and not ca.established


async def test_a_row_whose_appetite_is_unknown_is_shown_but_does_not_establish_an_answer(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, appetite="unknown")
    ans = await ask(engines, a, car, jurisdictions=("US-TX",))
    assert len(ans.matched) == 1 and not ans.established and ans.needs_semantic


@pytest.mark.parametrize("bad", ["TX", "us-tx", "Texas"])
def test_a_malformed_state_is_refused_not_silently_a_gap(bad: str) -> None:
    from uuid import uuid4

    with pytest.raises(ValueError, match="unresolved"):
        StructuredQuery(uuid4(), LABEL, jurisdictions=(bad,))
