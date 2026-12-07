"""Migrations 0026 and 0027: who may write a review, and what the database refuses.

Most of these pass the day they are written: the migrations exist. They are the specification the
release route is built against, and they stay green to prove the route's guards are not the only ones.
"""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from core.config.settings import DbRole
from core.db import plain_session
from core.db.session import queue_session
from core.models.runs import Queue
from tests.factories import make_tenant
from tests.g2c_release_helpers import GLOBAL, one, q, seed_run, x

pytestmark = pytest.mark.integration
REVIEW = "reviewed_by = 'x', reviewed_at = now(), review_decision = 'approved'"


async def tenant_with_halted_run(engines: Any) -> tuple[str, Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    return t, await seed_run(engines, t)


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
@pytest.mark.parametrize(
    "assignment",
    [
        "reviewed_by = 'x'",
        "review_decision = 'approved'",
        "reviewed_at = now()",
        "release_of = run_id",
        "mode = 'release'",
    ],
)
async def test_an_ingest_worker_cannot_write_a_review_or_a_release_link(
    engines: Any, role: DbRole, assignment: str
) -> None:
    if role is DbRole.TENANT:
        tenant, queue = (await tenant_with_halted_run(engines))[0], Queue.TENANT
        run = (
            await q(engines, "SELECT run_id FROM ingestion_runs WHERE tenant_id = :t", t=tenant)
        )[0][0]
    else:
        tenant, queue = GLOBAL, Queue.GLOBAL
        run = await seed_run(engines, GLOBAL)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with queue_session(engines[role], queue, tenant) as s:
            await s.execute(
                text(f"UPDATE ingestion_runs SET {assignment} WHERE run_id = :r"), {"r": run}
            )


@pytest.mark.parametrize("role", [DbRole.TENANT, DbRole.GLOBAL])
async def test_an_ingest_worker_still_updates_the_columns_it_always_did(
    engines: Any, role: DbRole
) -> None:
    if role is DbRole.TENANT:
        tenant, queue = (await tenant_with_halted_run(engines))[0], Queue.TENANT
        run = (
            await q(engines, "SELECT run_id FROM ingestion_runs WHERE tenant_id = :t", t=tenant)
        )[0][0]
    else:
        tenant, queue = GLOBAL, Queue.GLOBAL
        run = await seed_run(engines, GLOBAL)
    async with queue_session(engines[role], queue, tenant) as s:
        res = await s.execute(
            text("UPDATE ingestion_runs SET outcome = 'error', halt_reason = 'x',"
                 " proposed_diff = '{}'::jsonb, finished_at = now() WHERE run_id = :r"),
            {"r": run},
        )  # fmt: skip
        assert res.rowcount == 1  # type: ignore[attr-defined]


async def test_the_service_role_writes_the_review_columns(engines: Any) -> None:
    _, run = await tenant_with_halted_run(engines)
    await x(engines, f"UPDATE ingestion_runs SET {REVIEW} WHERE run_id = :r", r=run)
    row = await one(engines, "SELECT reviewed_by, review_decision FROM ingestion_runs"
                    " WHERE run_id = :r", r=run)  # fmt: skip
    assert tuple(row) == ("x", "approved")


async def fails(engines: Any, sql: str, **p: Any) -> str:
    """The database's refusal, as text. A statement that is NOT refused fails the test."""
    with pytest.raises(IntegrityError) as err:
        async with plain_session(engines[DbRole.SERVICE]) as s:
            await s.execute(text(sql), p)
    return str(err.value)


@pytest.mark.parametrize(
    "assignment",
    ["review_decision = 'approved'", "reviewed_by = 'x'", "reviewed_by = 'x', reviewed_at = now()",
     "review_decision = 'approved', reviewed_at = now()"],
)  # fmt: skip
async def test_a_review_with_a_part_missing_is_refused(engines: Any, assignment: str) -> None:
    _, run = await tenant_with_halted_run(engines)
    msg = await fails(engines, f"UPDATE ingestion_runs SET {assignment} WHERE run_id = :r", r=run)
    assert "ingestion_runs_review_complete" in msg


async def test_a_decision_with_an_unknown_value_is_refused(engines: Any) -> None:
    _, run = await tenant_with_halted_run(engines)
    msg = await fails(engines, "UPDATE ingestion_runs SET reviewed_by = 'x', reviewed_at = now(),"
                      " review_decision = 'maybe' WHERE run_id = :r", r=run)  # fmt: skip
    assert "review_decision" in msg


@pytest.mark.parametrize("outcome", ["pending", "ok", "noop", "error"])
async def test_a_decision_on_a_run_that_did_not_halt_is_refused(engines: Any, outcome: str) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    run = await seed_run(engines, t, outcome=outcome)
    msg = await fails(engines, f"UPDATE ingestion_runs SET {REVIEW} WHERE run_id = :r", r=run)
    assert "ingestion_runs_review_only_halted" in msg


async def test_a_reviewed_run_cannot_leave_halted(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    run = await seed_run(engines, t, reviewed=True)
    msg = await fails(engines, "UPDATE ingestion_runs SET outcome = 'ok' WHERE run_id = :r", r=run)
    assert "ingestion_runs_review_only_halted" in msg


async def test_a_release_run_must_say_what_it_releases_and_only_a_release_run_may(
    engines: Any,
) -> None:
    t, halted = await tenant_with_halted_run(engines)
    base = ("INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key,"
            " outcome, mode, release_of, created_at) VALUES (:r, :t, 'tenant-ingest', :tr, 'k',"
            " 'pending', :m, :ro, now())")  # fmt: skip
    for mode, release_of in (("release", None), ("normal", halted), ("rebaseline", halted)):
        msg = await fails(engines, base, r=uuid4(), t=t, tr=uuid4(), m=mode, ro=release_of)
        assert "ingestion_runs_release_pair" in msg, (mode, release_of)


async def test_a_release_of_another_tenants_run_is_refused(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        a, b = await make_tenant(s), await make_tenant(s)
    theirs = await seed_run(engines, b, reviewed=True)  # approved: only the tenant differs
    msg = await fails(
        engines,
        "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key,"
        " outcome, mode, release_of, created_at) VALUES (:r, :t, 'tenant-ingest', :tr, 'k',"
        " 'pending', 'release', :ro, now())",
        r=uuid4(), t=a, tr=uuid4(), ro=theirs,
    )  # fmt: skip
    assert "ingestion_runs_release_of_fk" in msg


async def test_a_halted_run_has_at_most_one_release_run(engines: Any) -> None:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        t = await make_tenant(s)
    halted = await seed_run(engines, t, reviewed=True)  # approved: only the second release differs
    await seed_run(engines, t, outcome="pending", mode="release", release_of=halted)
    msg = await fails(
        engines,
        "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key,"
        " outcome, mode, release_of, created_at) VALUES (:r, :t, 'tenant-ingest', :tr, 'k',"
        " 'pending', 'release', :ro, now())",
        r=uuid4(), t=t, tr=uuid4(), ro=halted,
    )  # fmt: skip
    assert "ingestion_runs_one_release" in msg
