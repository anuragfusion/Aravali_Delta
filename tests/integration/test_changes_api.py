"""GET /v1/changes (agency) and GET /v1/admin/changes (service): what changed, DERIVED from the
ledger (`superseded_by` links old chunk to new; appetite rows hang off `source_chunk_id`). Raw
values only, never a resolved verdict; only live, confirmed rows (invariant 19); every change is
cited (invariant 11). Phase G2c."""

from typing import Any

import pytest
import pytest_asyncio

from core.config.settings import Settings
from tests.g2c_read_helpers import (
    T1,
    T2,
    T3,
    T4,
    agency,
    appetite_of,
    by_label,
    fresh_label,
    get_changes,
    make_change,
    svc,
)  # fmt: skip

pytestmark = pytest.mark.integration
ADMIN = "/v1/admin/tenants/{}/changes"


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    from tests.g2c_read_helpers import read_env

    async with read_env(settings, engines) as e:
        yield e


def tok(env: Any, who: str = "a", **claims: Any) -> dict[str, str]:
    return agency(env["settings"], env["w"].t[who], **claims)


async def items(env: Any, who: str = "a", **params: Any) -> list[dict[str, Any]]:
    r = await get_changes(env, tok(env, who), **params)
    assert r.status_code == 200, r.text
    return r.json()["items"]  # type: ignore[no-any-return]


async def test_a_replaced_row_carries_the_old_value_as_before_and_the_new_as_after(
    env: Any,
) -> None:
    label = fresh_label()
    ids = await make_change(env, "g", label=label, before="target", after="declined", at=T2)
    (c,) = by_label(await items(env), label)
    assert (appetite_of(c["before"]), appetite_of(c["after"])) == ("target", "declined")
    assert c["source_chunk_id"] == str(ids["new"])
    assert c["document_id"] == str(ids["document"])
    assert c["carrier_id"] == str(env["w"].carrier)
    assert (c["lob_code"], c["jurisdiction_code"], c["class_label"]) == ("TEST_LOB", "US-TX", label)
    assert c["changed_at"].startswith("2031-02-01")


async def test_a_brand_new_row_has_no_before(env: Any) -> None:
    label = fresh_label()
    await make_change(env, "g", label=label, before=None, after="acceptable", at=T2)
    (c,) = by_label(await items(env), label)
    assert c.get("before") is None and appetite_of(c["after"]) == "acceptable"


async def test_a_retirement_with_no_successor_has_no_after(env: Any) -> None:
    label = fresh_label()
    ids = await make_change(env, "g", label=label, before="restricted", after=None, at=T2)
    (c,) = by_label(await items(env), label)
    assert appetite_of(c["before"]) == "restricted" and c.get("after") is None
    assert c["source_chunk_id"] == str(ids["old"])


async def test_a_change_is_raw_values_never_a_resolved_verdict(env: Any) -> None:
    label = fresh_label()
    await make_change(env, "g", label=label, before="target", after="declined", at=T2)
    r = await get_changes(env, tok(env))
    (c,) = by_label(r.json()["items"], label)
    assert not {"verdict", "resolution", "winner", "gaps"} & set(c)
    assert "verdict" not in r.text and "not_established" not in r.text


async def test_every_change_carries_its_citation(env: Any) -> None:
    label = fresh_label()
    ids = await make_change(env, "g", label=label, before="target", after="declined", at=T2)
    (c,) = by_label(await items(env), label)
    cite = c["citation"]
    assert cite["source_id"] == str(ids["source"])
    assert cite["document_id"] == str(ids["document"])  # the doc_version_id of invariant 11
    assert cite["page"] == 2


async def test_since_keeps_only_changes_after_it(env: Any) -> None:
    early, late = fresh_label(), fresh_label()
    await make_change(env, "g", label=early, before="target", after="declined", at=T1)
    await make_change(env, "g", label=late, before="target", after="declined", at=T3)
    got = await items(env, since=T2.isoformat())
    assert by_label(got, early) == [] and len(by_label(got, late)) == 1
    both = await items(env, since=T1.replace(year=2030).isoformat())
    assert len(by_label(both, early)) == 1 and len(by_label(both, late)) == 1
    assert by_label(await items(env, since=T4.isoformat()), late) == []


async def test_since_must_be_an_iso_timestamp_a_bare_epoch_is_a_400(env: Any) -> None:
    for since in ("1700000000", "1700000000.5"):
        assert (await get_changes(env, tok(env), since=since)).status_code == 400, since
        r = await env["http"].get(
            ADMIN.format(env["w"].t["a"]), params={"since": since}, headers=svc()
        )
        assert r.status_code == 400, since
    bad = await get_changes(env, tok(env), since="last tuesday")
    assert bad.status_code in (400, 422)


async def test_a_quarantined_or_unconfirmed_row_never_appears(env: Any) -> None:
    quarantined, unconfirmed, confirmed = fresh_label(), fresh_label(), fresh_label()
    for who, label in (
        ("g", quarantined),
        ("a", unconfirmed),
    ):  # a failed enrichment; a level-2 row
        await make_change(
            env, who, label=label, before=None, after="target", at=T2, chunk_state="quarantined"
        )
    await make_change(env, "a", label=confirmed, before=None, after="target", at=T2)
    got = await items(env, "a")
    assert by_label(got, quarantined) == [] and by_label(got, unconfirmed) == []
    assert len(by_label(got, confirmed)) == 1  # the control: a confirmed level-2 row is a change
    admin = await env["http"].get(
        ADMIN.format(env["w"].t["a"]),
        params={"since": T1.isoformat(), "carrier_ids": str(env["w"].carrier)},
        headers=svc(),
    )
    seen = {i["class_label"] for i in admin.json()["items"]}
    assert not {unconfirmed} & seen and confirmed in seen
    glob = await env["http"].get(
        ADMIN.format("GLOBAL"), params={"since": T1.isoformat()}, headers=svc()
    )
    assert quarantined not in {i["class_label"] for i in glob.json()["items"]}


async def test_an_agency_sees_global_and_own_changes_never_another_agencys(env: Any) -> None:
    mine, theirs, shared = fresh_label(), fresh_label(), fresh_label()
    await make_change(env, "a", label=mine, before=None, after="target", at=T2)
    await make_change(env, "b", label=theirs, before=None, after="declined", at=T2)
    await make_change(env, "g", label=shared, before=None, after="acceptable", at=T2)
    got = {i["class_label"] for i in await items(env, "a")}
    assert {mine, shared} <= got and theirs not in got
    r = await get_changes(env, tok(env, "a"))
    assert theirs not in r.text


async def test_the_service_variant_reads_the_tenant_named_in_the_path(env: Any) -> None:
    w = env["w"]
    a, b, g = fresh_label(), fresh_label(), fresh_label()
    await make_change(env, "a", label=a, before=None, after="target", at=T2)
    await make_change(env, "b", label=b, before=None, after="target", at=T2)
    await make_change(env, "g", label=g, before=None, after="target", at=T2)
    base = {"since": T1.isoformat(), "carrier_ids": str(w.carrier)}
    for tenant, want, other in ((w.t["a"], a, b), ("GLOBAL", g, a)):
        r = await env["http"].get(ADMIN.format(tenant), params=base, headers=svc())
        seen = {i["class_label"] for i in r.json()["items"]}
        assert want in seen and other not in seen


async def test_a_tenant_named_on_the_agency_route_is_a_403_and_the_admin_route_is_closed(
    env: Any,
) -> None:
    w = env["w"]
    r = await get_changes(env, tok(env, "a"), tenant_id=w.t["b"])
    assert r.status_code == 403
    for role in ("agency_user", "agency_reviewer"):
        r = await env["http"].get(
            ADMIN.format(w.t["b"]),
            params={"since": T1.isoformat()},
            headers=tok(env, "a", role=role),
        )
        assert r.status_code == 403, role
    nobody = await env["http"].get("/v1/changes", params={"since": T1.isoformat()})
    assert nobody.status_code == 401


async def test_pages_cover_every_change_once_in_the_same_order_as_one_page(env: Any) -> None:
    labels = [fresh_label() for _ in range(3)]
    for label, at in zip(labels, (T2, T3, T4), strict=True):
        await make_change(env, "a", label=label, before="target", after="declined", at=at)
    headers = tok(env, "a")
    pages: list[list[dict[str, Any]]] = []
    cursor = None
    for _ in range(10):
        extra = {"cursor": cursor} if cursor else {}
        r = await get_changes(env, headers, limit=2, **extra)
        assert r.status_code == 200, r.text
        pages.append(r.json()["items"])
        cursor = r.json()["next_cursor"]
        if cursor is None:
            break
    assert [len(p) for p in pages] == [2, 1]
    flat = [i["source_chunk_id"] for p in pages for i in p]
    assert len(flat) == len(set(flat)) == 3
    whole = await get_changes(env, headers, limit=200)
    assert [i["source_chunk_id"] for i in whole.json()["items"]] == flat
    assert [i["class_label"] for i in whole.json()["items"]] == labels  # oldest change first


async def test_a_change_with_unknown_jurisdiction_carries_its_mode_and_no_codes(env: Any) -> None:
    label, known = fresh_label(), fresh_label()
    await make_change(env, "g", label=label, before=None, after="target", at=T2, jur=None)
    await make_change(env, "g", label=known, before=None, after="target", at=T2)
    got = await items(env, "a")
    (unknown,) = by_label(got, label)
    assert unknown["jurisdiction_code"] is None and unknown["jurisdiction_mode"] == "unknown"
    assert by_label(got, known)[0]["jurisdiction_mode"] == "explicit_inclusion"
    adm = await env["http"].get(
        ADMIN.format("GLOBAL"), params={"since": T1.isoformat()}, headers=svc()
    )
    assert by_label(adm.json()["items"], label)[0]["jurisdiction_mode"] == "unknown"


async def test_every_change_says_placement_was_not_evaluated(env: Any) -> None:
    """Invariant 13: a change is not placement. Without the marker a producer reads 'carrier X now
    writes roofing' as a market and sends a submission nobody checked for licence or appointment."""
    label = fresh_label()
    await make_change(env, "g", label=label, before="declined", after="target", at=T2)
    agency_r = await get_changes(env, tok(env))
    base = {"since": T1.isoformat(), "carrier_ids": str(env["w"].carrier)}
    admin_r = await env["http"].get(ADMIN.format("GLOBAL"), params=base, headers=svc())
    for r in (agency_r, admin_r):
        (c,) = by_label(r.json()["items"], label)
        assert c["placement"] == {"status": "not_evaluated", "reason": "outside_resolution"}
