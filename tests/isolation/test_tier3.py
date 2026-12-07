"""docs/13: `test_tier3_content_never_enters_vector_store`. Tier 3 (loss runs, policies, ACORDs) is INPUT,
never corpus (docs/00): it lands in `clients`, `submissions`, `submission_profiles` and nowhere else. Never
deleted.

What this proves today: the schema gives tier 3 no way into the index, and rows written to the tier-3
tables leave the index untouched. What it does NOT prove: no submission producer exists yet (submissions are
deferred), so no real upload runs through it. When one exists, extend this test to push a document through
it and assert the same."""

from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from tests.search_helpers import World, axis

pytestmark = pytest.mark.integration
TIER3 = ("clients", "submissions", "submission_profiles")
INDEX = ("vector_store", "chunk_ledger", "documents", "sources_registry")
MARKER = "zzTierThreeMarker" + uuid4().hex[:8]


@pytest_asyncio.fixture
async def world(settings: Settings, engines: Any) -> Any:
    w = await World(engines, settings).build()
    await w.add("a", "an ordinary corpus row", axis(0))
    return w


async def scalar(engines: Any, sql: str, **p: Any) -> Any:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        return (await s.execute(text(sql), p)).scalar_one()


async def test_no_foreign_key_joins_a_tier3_table_to_the_index_in_either_direction(
    engines: Any,
) -> None:
    n = await scalar(
        engines,
        """SELECT count(*) FROM information_schema.table_constraints tc
           JOIN information_schema.constraint_column_usage ccu USING (constraint_name, constraint_schema)
           WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
             AND ((tc.table_name = ANY(:t3) AND ccu.table_name = ANY(:ix))
               OR (tc.table_name = ANY(:ix) AND ccu.table_name = ANY(:t3)))""",
        t3=list(TIER3),
        ix=list(INDEX),
    )
    assert n == 0


async def test_an_index_table_has_no_column_that_could_carry_a_client_or_a_submission(
    engines: Any,
) -> None:
    # a chunk that points at a client is a tier-3 chunk: the column that would allow it must not exist
    n = await scalar(
        engines,
        """SELECT count(*) FROM information_schema.columns
           WHERE table_schema = 'public' AND table_name = ANY(:ix)
             AND column_name IN ('client_id', 'submission_id', 'profile_id')""",
        ix=list(INDEX),
    )
    assert n == 0


async def test_tier3_content_never_enters_vector_store(world: Any, engines: Any) -> None:
    a = world.t["a"]
    before = {t: await scalar(engines, f"SELECT count(*) FROM {t}") for t in INDEX}  # noqa: S608
    async with plain_session(engines[DbRole.SERVICE]) as s:
        client, sub = uuid4(), uuid4()
        await s.execute(
            text("INSERT INTO clients (client_id, tenant_id, name) VALUES (:c, :t, :n)"),
            {"c": client, "t": a, "n": f"Fictitious client {MARKER}"},
        )
        await s.execute(
            text(
                "INSERT INTO submissions (submission_id, tenant_id, client_id, status, created_at) "
                "VALUES (:s, :t, :c, 'received', now())"
            ),
            {"s": sub, "t": a, "c": client},
        )
        await s.execute(
            text(
                "INSERT INTO submission_profiles (profile_id, tenant_id, submission_id, version, facts, created_at) "
                "VALUES (:p, :t, :s, 1, CAST(:f AS jsonb), now())"
            ),
            {"p": uuid4(), "t": a, "s": sub, "f": f'{{"loss_summary": "{MARKER}"}}'},
        )
    after = {t: await scalar(engines, f"SELECT count(*) FROM {t}") for t in INDEX}  # noqa: S608
    assert after == before
    found = await scalar(
        engines,
        "SELECT count(*) FROM vector_store WHERE tsv @@ plainto_tsquery('simple', :m)",
        m=MARKER,
    )
    assert found == 0
    assert (
        await scalar(
            engines,
            "SELECT count(*) FROM chunk_ledger WHERE provenance::text LIKE :m",
            m=f"%{MARKER}%",
        )
        == 0
    )
