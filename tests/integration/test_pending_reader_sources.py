"""fetch_reader_source_ids_not_at (ADR 0050 addendum): the sources an entries backfill can serve.

A source is listed only when its last ok run is NOT at the live run version AND its latest document
has a stored reader reply under the live replies version. Synthetic ids only.
"""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session
from core.db.repositories import reader_replies as rr
from core.db.repositories.sources import fetch_reader_source_ids_not_at
from core.hashing.hashes import raw_hash
from tests.factories import GLOBAL, make_source

pytestmark = pytest.mark.integration
REPLY = {"reading": {"sections": []}, "failure": None, "prompt_version": "v-1"}


async def source(engines: Any, run_version: str | None, replies: str | None) -> UUID:
    """A GLOBAL source with one document, one ok run at `run_version`, replies under `replies`."""
    raw = raw_hash(uuid4().bytes)
    async with plain_session(engines[DbRole.SERVICE]) as s:
        sid = await make_source(s, GLOBAL, "carrier_site")
        await s.execute(
            text(
                "INSERT INTO documents (document_id, tenant_id, source_id, raw_hash, content_hash, "
                "revision, fetched_at) VALUES (:d, :t, :s, :rh, 'c', 1, now())"
            ),
            {"d": uuid4(), "t": GLOBAL, "s": sid, "rh": raw},
        )
        await s.execute(
            text(
                "INSERT INTO ingestion_runs (run_id, tenant_id, queue, trace_id, source_object_key,"
                " source_id, outcome, mode, reader_version, reader_counts, created_at, finished_at)"
                " VALUES (:r, :t, 'global-ingest', :tr, 'k', :s, 'ok', 'normal', CAST(:rv AS text),"
                " CASE WHEN CAST(:rv AS text) IS NULL THEN NULL ELSE '{}'::jsonb END, now(), now())"
            ),
            {"r": uuid4(), "t": GLOBAL, "tr": uuid4(), "s": sid, "rv": run_version},
        )
    if replies is not None:
        async with plain_session(engines[DbRole.GLOBAL]) as s:
            await rr.insert_reader_replies(s, raw, replies, {(1, "sections"): REPLY})
    return sid


async def listed(engines: Any, run_v: str, rep_v: str) -> set[UUID]:
    async with plain_session(engines[DbRole.GLOBAL]) as s:
        return set(await fetch_reader_source_ids_not_at(s, run_v, rep_v))


async def test_only_a_source_not_at_the_live_version_with_stored_replies_is_listed(
    engines: Any,
) -> None:
    rep, run_v = f"r-{uuid4().hex[:8]}", f"r-{uuid4().hex[:8]}+s6"
    pending = await source(engines, "old-version", rep)
    pattern_run = await source(engines, None, rep)  # never read by the page reader: NULL version
    at_live = await source(engines, run_v, rep)
    no_replies = await source(engines, "old-version", None)
    other_replies = await source(engines, "old-version", f"{rep}-other")
    got = await listed(engines, run_v, rep)
    assert pending in got and pattern_run in got
    assert at_live not in got  # already read at the live version: its entries came with that run
    assert no_replies not in got and other_replies not in got  # nothing stored to serve it from
