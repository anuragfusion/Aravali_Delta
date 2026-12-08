"""GET /v1/admin/ops: one row per source across every tenant, operational metadata only (owner ruling
2026-12-07). Problems first; `status=` narrows to one health. No chunk or SOP text, no tenant document
name (a tenant source's URL can carry one). The view is not an alert: nothing here tells anyone."""

from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.fakes import service_token
from tests.g2c_read_helpers import agency, bearer, new_chunks, new_document, read_env, svc
from tests.g2c_release_helpers import seed_run

pytestmark = pytest.mark.integration
PATH = "/v1/admin/ops"
ALLOWED = {
    "tenant_id", "source_id", "source_type", "carrier_id", "url", "source_status",
    "consecutive_failures", "last_crawled_at", "last_changed_at", "health",
    "live_chunks", "retired_chunks", "quarantined_chunks", "review_chunks", "open_runs",
    "oldest_open_run_at",
    "last_run_id", "last_run_outcome", "last_halt_reason", "last_run_finished_at",
}  # fmt: skip
SECRET = "agency-private-sop-name"


@pytest_asyncio.fixture
async def env(settings: Settings, engines: Any) -> Any:
    async with read_env(settings, engines) as e:
        yield e


async def source(env: Any, tenant: str, status: str = "active", url: str | None = None) -> UUID:
    sid = uuid4()
    kind = "carrier_site" if tenant == "GLOBAL" else "upload"
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text("INSERT INTO sources_registry (source_id, tenant_id, source_type, url, status)"
                 " VALUES (:s, :t, :k, :u, :st)"),
            {"s": sid, "t": tenant, "k": kind, "u": url, "st": status},
        )  # fmt: skip
    return sid


async def run_for(
    env: Any, tenant: str, sid: UUID, outcome: str, reason: str | None = None
) -> None:
    run = await seed_run(env["engines"], tenant, outcome=outcome)
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(
            text("UPDATE ingestion_runs SET source_id = :s, halt_reason = :h,"
                 " finished_at = CASE WHEN :o = 'pending' THEN NULL ELSE now() END"
                 " WHERE run_id = :r"),
            {"s": sid, "h": reason, "o": outcome, "r": run},
        )  # fmt: skip


async def rows(env: Any, **params: Any) -> list[dict[str, Any]]:
    r = await env["http"].get(PATH, params={"limit": 1000, **params}, headers=svc())
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def mine(items: list[dict[str, Any]], *sids: UUID) -> list[dict[str, Any]]:
    want = {str(s) for s in sids}
    return [i for i in items if i["source_id"] in want]


async def test_the_ops_view_carries_no_text_and_no_tenant_document_name(env: Any) -> None:
    t = env["w"].t["a"]
    tenant_src = await source(env, t, url=f"https://agency.example/{SECRET}.pdf")
    global_src = await source(env, "GLOBAL", url="https://carrier.example/guide.pdf")
    doc = await new_document(env["engines"], t, tenant_src)
    await new_chunks(env["engines"], t, tenant_src, doc, live=1)
    r = await env["http"].get(PATH, params={"limit": 1000}, headers=svc())
    assert SECRET not in r.text
    items = mine(r.json()["items"], tenant_src, global_src)
    assert all(set(i) <= ALLOWED for i in r.json()["items"])
    by = {i["source_id"]: i for i in items}
    assert by[str(tenant_src)]["url"] is None
    assert by[str(global_src)]["url"] == "https://carrier.example/guide.pdf"


async def test_the_ops_view_is_service_only(env: Any) -> None:
    http = env["http"]
    assert (await http.get(PATH)).status_code == 401
    for headers in (
        agency(env["settings"], env["w"].t["a"]),
        bearer(service_token(role="fbspl_reviewer")),
    ):
        assert (await http.get(PATH, headers=headers)).status_code == 403


async def test_a_source_row_counts_its_chunks_and_names_its_last_run(env: Any) -> None:
    t = env["w"].t["b"]
    sid = await source(env, t, status="halted")
    doc = await new_document(env["engines"], t, sid)
    await new_chunks(env["engines"], t, sid, doc, live=2, retired=1, quarantined=1)
    await run_for(env, t, sid, "halted", "mass_change")
    (row,) = mine(await rows(env), sid)
    assert (row["live_chunks"], row["retired_chunks"], row["quarantined_chunks"]) == (2, 1, 1)
    assert (row["last_run_outcome"], row["last_halt_reason"]) == ("halted", "mass_change")
    assert row["health"] == "halted" and row["tenant_id"] == t


async def test_problems_come_before_healthy_sources(env: Any) -> None:
    t = env["w"].t["a"]
    ok, failing, halted = await source(env, t), await source(env, t), await source(env, t, "halted")
    await run_for(env, t, ok, "ok")
    await run_for(env, t, failing, "error", "enqueue_failed")
    order = [i["source_id"] for i in mine(await rows(env), ok, failing, halted)]
    assert order == [str(halted), str(failing), str(ok)]


async def test_an_open_run_is_a_problem_and_says_how_old_it_is(env: Any) -> None:
    t = env["w"].t["a"]
    sid = await source(env, t)
    await run_for(env, t, sid, "pending")
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "pending" and row["open_runs"] == 1
    assert row["oldest_open_run_at"] is not None


async def test_status_narrows_to_one_health(env: Any) -> None:
    t = env["w"].t["a"]
    halted, ok = await source(env, t, "halted"), await source(env, t)
    items = await rows(env, status="halted")
    assert {i["health"] for i in items} == {"halted"}
    assert mine(items, halted) and not mine(items, ok)


async def test_an_unknown_status_is_a_422_and_a_tenant_in_the_query_is_refused(env: Any) -> None:
    http = env["http"]
    assert (await http.get(PATH, params={"status": "fine"}, headers=svc())).status_code == 422
    r = await http.get(PATH, params={"tenant_id": env["w"].t["a"]}, headers=svc())
    assert r.status_code in (400, 403, 422)  # invariant 18: a service token narrows by path only


async def test_blocked_parked_and_unsupported_format_are_each_counted_apart(env: Any) -> None:
    """Owner ruling: a gap must show. A geo-blocked source, a parked one and an HTML one we cannot read
    yet are three different gaps, each its own health and each narrowable with status=."""
    blocked = await source(env, "GLOBAL", "blocked", f"https://c.example/{uuid4().hex}.pdf")
    parked = await source(env, "GLOBAL", "parked", f"https://c.example/{uuid4().hex}.pdf")
    html = await source(env, "GLOBAL", "active", f"https://c.example/{uuid4().hex}")
    async with plain_session(env["engines"][DbRole.SERVICE]) as s:
        await s.execute(text("UPDATE sources_registry SET expected_format = 'html' WHERE source_id = :s"),
                        {"s": html})  # fmt: skip
    want = {blocked: "blocked", parked: "parked", html: "unsupported_format"}
    for sid, health in want.items():
        (row,) = mine(await rows(env, status=health), sid)
        assert row["health"] == health


async def test_a_disabled_source_is_disabled_whatever_its_last_run_did(env: Any) -> None:
    """Dev, 2026-12-08: two disabled sources (a cleanup duplicate, a duplicate-bytes source) showed as
    failing for ever, because their last run was an error. Disabled is an operator's decision; it
    outranks a run that can never run again."""
    t = env["w"].t["a"]
    sid = await source(env, t, "disabled")
    await run_for(env, t, sid, "error", "duplicate_bytes")
    (row,) = mine(await rows(env), sid)
    assert row["health"] == "disabled"
