"""core/assemble.py builds resolution's input bundle with exact-key queries (docs/07): hard rules and
facts come from SQL on the filters, never from retrieval. Real Postgres, as the request role, so row
security is the boundary. Everything is fictitious."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from core.assemble import AssembleRequest, assemble
from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories import resolution_inputs as q
from core.models.context import TenantContext
from core.models.ids import uuid7
from core.models.resolution import Discovery
from tests.factories import GLOBAL, make_carrier, make_chain
from tests.integration.test_route import LABEL, put, two_tenants
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration


def req(car: UUID, *juris: str, label: str | None = LABEL, **kw: Any) -> AssembleRequest:
    return AssembleRequest(
        carrier_ids=(car,), jurisdictions=tuple(juris), lob_code="TEST_LOB", class_label=label, **kw
    )


async def more_cars(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_carrier(s)


async def run(engines: Any, tenant: str, r: AssembleRequest) -> Any:
    return await assemble(engines[DbRole.API], TenantContext(tenant), r)


async def licence(engines: Any, tenant: str, juris: str, **kw: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO tenant_jurisdictions (licence_id, tenant_id, jurisdiction_code, "
                "licence_type, loa_codes, surplus_lines, effective_from, effective_to) VALUES "
                "(:id, :t, :j, 'producer', CAST(:loa AS text[]), :sl, CAST(:f AS date), CAST(:to AS date))"
            ),
            {"id": uuid7(), "t": tenant, "j": juris, "loa": kw.get("loa", ["TEST_LOB"]),
             "sl": kw.get("sl"), "f": kw.get("f"), "to": kw.get("to")},
        )  # fmt: skip


async def appointment(engines: Any, tenant: str, car: UUID, juris: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "INSERT INTO tenant_carrier_appointments (appointment_id, tenant_id, carrier_id, "
                "jurisdiction_code, appointment_type) VALUES (:id, :t, :c, :j, 'direct')"
            ),
            {"id": uuid7(), "t": tenant, "c": car, "j": juris},
        )


async def sop(engines: Any, tenant: str, *, car: UUID | None, superseded: bool = False) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        _, _, chunk = await make_chain(s, tenant)
        rid = uuid7()
        await s.execute(
            text(
                "INSERT INTO sop_rules (rule_id, tenant_id, chunk_id, sop_kind, directive, rule_text, "
                "carrier_id, effective_from) VALUES (:r, :t, :c, 'carrier_preference', 'prohibit', "
                "'fictitious rule', :car, '2026-01-01')"
            ),
            {"r": rid, "t": tenant, "c": chunk, "car": car},
        )
        if superseded:
            new = uuid7()
            await s.execute(
                text(
                    "INSERT INTO sop_rules (rule_id, tenant_id, chunk_id, sop_kind, directive, "
                    "rule_text, carrier_id, effective_from) VALUES (:r, :t, :c, 'carrier_preference', "
                    "'prefer', 'newer', :car, '2026-06-01')"
                ),
                {"r": new, "t": tenant, "c": chunk, "car": car},
            )
            await s.execute(
                text("UPDATE sop_rules SET superseded_by = :n WHERE rule_id = :r"),
                {"n": new, "r": rid},
            )
    return rid


# --- statements: the facts ---------------------------------------------------------------------


async def test_the_bundle_holds_global_and_the_tenants_own_rows_never_another_tenants(
    engines: Any,
) -> None:
    car, a, b = await two_tenants(engines)
    await put(engines, GLOBAL, car)
    await put(engines, a, car, appetite="declined")
    await put(engines, b, car, appetite="restricted")
    bundle = await run(engines, a, req(car, "US-TX"))
    got = {(s.authority_type, s.value) for s in bundle.statements}
    assert got == {("carrier_published", "target"), ("carrier_to_agency", "declined")}
    assert all(s.carrier_id == str(car) and s.coverage == "state" for s in bundle.statements)


async def test_a_quarantined_level2_row_is_not_in_the_bundle(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, a, car, state="quarantined")
    assert (await run(engines, a, req(car, "US-TX"))).statements == ()


async def test_other_states_carriers_and_classes_are_not_fetched(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, jur="US-OK")
    await put(engines, GLOBAL, car, label="Another class")
    assert (await run(engines, a, req(car, "US-TX"))).statements == ()


async def test_the_class_label_matches_case_and_spacing_insensitively(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car)
    assert (
        len((await run(engines, a, req(car, "US-TX", label=f"  {LABEL.upper()} "))).statements) == 1
    )


async def test_a_row_with_no_resolved_scope_arrives_as_unresolved_never_as_a_state(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, jur=None)
    (s,) = (await run(engines, a, req(car, "US-TX"))).statements
    assert (s.coverage, s.jurisdiction) == ("unresolved", None)


async def test_as_of_is_honoured(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, valid_to="2025-12-31")
    assert (await run(engines, a, req(car, "US-TX"))).statements == ()
    past = await run(engines, a, req(car, "US-TX", as_of=date(2025, 6, 1)))
    assert len(past.statements) == 1


# --- which states -------------------------------------------------------------------------------


async def test_a_request_with_states_uses_them(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await licence(engines, a, "US-CA")
    bundle = await run(engines, a, req(car, "US-TX"))
    assert (bundle.jurisdictions, bundle.basis) == (("US-TX",), "request")


async def test_an_empty_request_uses_the_licensed_set_and_says_so(engines: Any) -> None:
    car, a, b = await two_tenants(engines)
    await licence(engines, a, "US-TX")
    await licence(engines, a, "US-OK")
    await licence(engines, b, "US-CA")
    bundle = await run(engines, a, req(car))
    assert bundle.jurisdictions == ("US-OK", "US-TX")
    assert bundle.basis == "tenant_licensed_set"


async def test_a_tenant_with_no_licences_and_no_request_gets_an_empty_bundle(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    bundle = await run(engines, a, req(car))
    assert (bundle.jurisdictions, bundle.statements, bundle.licences) == ((), (), ())


# --- placement inputs, SOP rules ----------------------------------------------------------------


async def test_licences_and_appointments_are_the_tenants_own_for_the_requested_keys(
    engines: Any,
) -> None:
    car, a, b = await two_tenants(engines)
    await licence(engines, a, "US-TX")
    await licence(engines, a, "US-CA")
    await licence(engines, b, "US-TX")
    await appointment(engines, a, car, "US-TX")
    await appointment(engines, a, car, "US-CA")
    await appointment(engines, b, car, "US-TX")
    bundle = await run(engines, a, req(car, "US-TX"))
    assert [x.jurisdiction for x in bundle.licences] == ["US-TX"]
    assert [x.jurisdiction for x in bundle.appointments] == ["US-TX"]
    assert all(x.carrier_id == str(car) for x in bundle.appointments)


async def test_a_licence_with_no_dates_is_still_a_licence(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await licence(engines, a, "US-TX")  # effective_from and effective_to are NULL
    (lic,) = (await run(engines, a, req(car, "US-TX"))).licences
    assert (lic.effective_from, lic.effective_to) == (None, None)


async def test_sop_rules_are_this_tenants_for_this_carrier_or_every_carrier(engines: Any) -> None:
    car, a, b = await two_tenants(engines)
    mine = await sop(engines, a, car=car)
    anyone = await sop(engines, a, car=None)
    await sop(engines, a, car=await _other_carrier(engines))
    await sop(engines, b, car=car)
    bundle = await run(engines, a, req(car, "US-TX"))
    assert {r.rule_id for r in bundle.sop_rules} == {str(mine), str(anyone)}


async def test_a_superseded_sop_rule_is_not_fetched(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    old = await sop(engines, a, car=car, superseded=True)
    ids = {r.rule_id for r in (await run(engines, a, req(car, "US-TX"))).sop_rules}
    assert str(old) not in ids and len(ids) == 1


async def test_sop_rules_come_back_with_no_retrieval_at_all(engines: Any) -> None:
    # the rule is fetched by exact query on the filters whatever retrieval returned (docs/07)
    car, a, _ = await two_tenants(engines)
    await sop(engines, a, car=car)
    assert len((await run(engines, a, req(car, "US-TX"))).sop_rules) == 1


# --- chunk scopes: the second exact check of a gap ----------------------------------------------


async def test_live_chunks_give_their_scope_never_their_text(
    engines: Any, settings: Settings
) -> None:
    w = await World(engines, settings).build()
    mine = await w.add("a", "agency note", axis(1), jurisdictions=("US-TX",))
    vague = await w.add("g", "guide note", axis(2), mode="varies_unspecified", jurisdictions=())
    await w.add("b", "other agency note", axis(3), jurisdictions=("US-TX",))
    bundle = await assemble(engines[DbRole.API], TenantContext(w.t["a"]), req(w.carrier, "US-TX"))
    got = {c.chunk_id: (c.coverage, c.jurisdictions) for c in bundle.chunk_scopes}
    assert got == {str(mine): ("state", ("US-TX",)), str(vague): ("unresolved", ())}


async def _other_carrier(engines: Any) -> UUID:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return await make_carrier(s)


async def test_assemble_refuses_any_engine_but_the_request_role(engines: Any) -> None:
    # core/ does not leave its isolation to the caller: a service engine would read every tenant
    car, a, _ = await two_tenants(engines)
    for role in (DbRole.SERVICE, DbRole.GLOBAL, DbRole.TENANT, DbRole.OWNER):
        with pytest.raises(PermissionError):
            await assemble(engines[role], TenantContext(a), req(car, "US-TX"))
    await assemble(engines[DbRole.API], TenantContext(a), req(car, "US-TX"))


async def test_chunk_scopes_carry_carrier_line_and_authority(
    engines: Any, settings: Settings
) -> None:
    w = await World(engines, settings).build()
    mine = await w.add("a", "agency note", axis(1), jurisdictions=("US-TX",))
    bundle = await assemble(engines[DbRole.API], TenantContext(w.t["a"]), req(w.carrier, "US-TX"))
    (c,) = [x for x in bundle.chunk_scopes if x.chunk_id == str(mine)]
    assert (c.carrier_id, c.authority_type) == (str(w.carrier), "carrier_to_agency")
    assert c.lob_codes == ()  # untagged: enrichment has not filled lob_codes yet


async def test_rows_that_carve_out_the_asked_state_are_fetched_with_their_exclusions(
    engines: Any,
) -> None:
    car, a, _ = await two_tenants(engines)
    await put(
        engines,
        GLOBAL,
        car,
        jur=None,
        mode="all_except",
        res="blocked_on_reference",
        excl=["US-TX"],
    )
    await put(engines, GLOBAL, car, jur="US-OK", mode="all_except", res="expanded", excl=["US-TX"])
    got = (await run(engines, a, req(car, "US-TX"))).statements
    assert {(s.coverage, s.excluded) for s in got} == {
        ("unresolved", ("US-TX",)),
        ("state", ("US-TX",)),
    }


async def test_a_row_excluding_some_other_state_is_not_fetched_for_this_one(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car, jur="US-OK", mode="all_except", res="expanded", excl=["US-NY"])
    assert (await run(engines, a, req(car, "US-TX"))).statements == ()


async def test_no_carrier_means_the_carriers_that_have_rows_for_the_class(engines: Any) -> None:
    c1, a, _ = await two_tenants(engines)
    c2 = await more_cars(engines)
    label = f"Fictitious class {uuid4().hex[:8]}"
    await put(engines, GLOBAL, c1, label=label)
    await put(engines, GLOBAL, c2, label=label)
    r = AssembleRequest((), ("US-TX",), "TEST_LOB", label, cap=20)
    b = await run(engines, a, r)
    assert (set(b.carriers), b.matched) == ({str(c1), str(c2)}, 2)
    assert {s.carrier_id for s in b.statements} == {str(c1), str(c2)}


async def test_the_cap_cuts_and_the_bundle_says_how_many_matched(engines: Any) -> None:
    c1, a, _ = await two_tenants(engines)
    c2 = await more_cars(engines)
    label = f"Fictitious class {uuid4().hex[:8]}"
    await put(engines, GLOBAL, c1, label=label)
    await put(engines, GLOBAL, c2, label=label)
    b = await run(engines, a, AssembleRequest((), ("US-TX",), "TEST_LOB", label, cap=1))
    assert (len(b.carriers), b.matched) == (1, 2)


async def test_named_carriers_are_never_discovered_or_capped(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    b = await run(engines, a, req(car, "US-TX"))
    assert (b.carriers, b.matched) == ((str(car),), None)


async def test_no_carrier_and_no_class_is_an_empty_bundle(engines: Any) -> None:
    _, a, _ = await two_tenants(engines)
    b = await run(engines, a, AssembleRequest((), ("US-TX",), None, None))
    assert (b.carriers, b.statements) == ((), ())


async def test_fetch_epochs_refuses_any_engine_but_the_request_role(engines: Any) -> None:
    # every core read of another scope's data checks its role, so nobody has to remember which ones do
    _, a, _ = await two_tenants(engines)
    for role in (DbRole.SERVICE, DbRole.GLOBAL, DbRole.TENANT, DbRole.OWNER):
        async with tenant_session(engines[role], TenantContext(a)) as s:
            with pytest.raises(PermissionError):
                await q.fetch_epochs(s, a, [], True)


async def test_the_bundle_carries_where_all_states_reaches_and_never_a_territory(
    engines: Any,
) -> None:
    """A guide naming no states answers, qualified, only there (docs/05; holdout Part A row 25)."""
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car)
    bundle = await run(engines, a, req(car, "US-TX"))
    assert {"US-TX", "US-DC"} <= bundle.reach
    assert not bundle.reach & {"US-GU", "US-PR", "US-VI", "US-AS", "US-MP"}


async def _provenance(engines: Any, chunk: UUID, prov: dict[str, Any]) -> None:
    import json

    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text(
                "UPDATE appetite_rows SET provenance = CAST(:p AS jsonb) WHERE source_chunk_id = :c"
            ),
            {"p": json.dumps(prov), "c": chunk},
        )


async def test_a_rows_conditions_reach_its_statement_and_an_old_footnote_is_a_note(
    engines: Any,
) -> None:
    """ADR 0043: `provenance.conditions` as written, and a row written before it (only
    `provenance.footnote`, kept by every re-baseline that did not change the chunk) is read as a note."""
    car, a, _ = await two_tenants(engines)
    chunk = await put(engines, GLOBAL, car)
    await _provenance(
        engines, chunk,
        {"footnote": "Certain coverages vary", "conditions": [
            {"kind": "restriction", "text": "Excl General Liability"}]},
    )  # fmt: skip
    (s,) = (await run(engines, a, req(car, "US-TX"))).statements
    assert {(c.kind, c.text) for c in s.conditions} == {
        ("note", "Certain coverages vary"),
        ("restriction", "Excl General Liability"),
    }


async def test_a_row_with_no_condition_has_none(engines: Any) -> None:
    car, a, _ = await two_tenants(engines)
    await put(engines, GLOBAL, car)
    (s,) = (await run(engines, a, req(car, "US-TX"))).statements
    assert s.conditions == ()


async def test_the_bundle_says_whether_discovery_ran(engines: Any) -> None:
    """Owner ruling 2026-12-08: `no_carriers` only after discovery ran. The bundle carries it: named,
    ran and found, ran and empty, or did not run with its reason. Never inferred from an empty list."""
    car, a, _ = await two_tenants(engines)  # tenant `a` has no licence
    label = f"Fictitious class {uuid4().hex[:8]}"
    await put(engines, GLOBAL, car, label=label)
    named = await run(engines, a, req(car, "US-TX"))
    found = await run(engines, a, AssembleRequest((), ("US-TX",), "TEST_LOB", label, cap=5))
    empty = await run(
        engines, a, AssembleRequest((), ("US-TX",), "TEST_LOB", f"none {uuid4().hex}", cap=5)
    )
    no_class = await run(engines, a, AssembleRequest((), ("US-TX",), None, None, cap=5))
    no_state = await run(engines, a, AssembleRequest((), (), "TEST_LOB", label, cap=5))
    got = [(b.discovery, b.discovery_reason) for b in (named, found, empty, no_class, no_state)]
    assert got == [
        (Discovery.NAMED, None), (Discovery.RAN_AND_FOUND, None), (Discovery.RAN_AND_EMPTY, None),
        (Discovery.DID_NOT_RUN, "no_class_label"), (Discovery.DID_NOT_RUN, "no_licensed_jurisdictions"),
    ]  # fmt: skip
