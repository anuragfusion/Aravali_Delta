"""A selective filter still returns k results through an HNSW index (PLAN Phase E; docs/12 spike b).

An HNSW index scans a fixed number of nearest vectors and THEN applies the filter, so a filter that
matches 1% of rows can leave the result short. `hnsw.iterative_scan = relaxed_order` keeps scanning
until k rows pass. The control below shows the shortfall this guards against, so the test cannot
pass vacuously. The index is built as the OWNER (index DDL never runs as the app role)."""

import random
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session, tenant_session
from core.db.repositories import search
from core.models.context import TenantContext
from core.retrieval.filters import build_filters
from tests.factories import make_chunk
from tests.search_helpers import World

pytestmark = pytest.mark.integration
DIM, ROWS, MATCHING, K = 16, 1200, 12, 6  # the filter matches 1% of rows


def unit(rng: random.Random, towards: float) -> str:
    """16 dimensions: `towards` along axis 0, plus noise. +1 is near the query, -1 far from it."""
    v = [towards] + [rng.gauss(0, 0.25) for _ in range(DIM - 1)]
    return "[" + ",".join(f"{x:.4f}" for x in v) + "]"


async def fill(w: World, engines: Any) -> list[UUID]:
    rng, made = random.Random(7), []
    source, doc = w.src["g"]
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for i in range(ROWS):
            texas = i < MATCHING
            code = "US-TX" if texas else "US-CA"
            chunk = await make_chunk(
                s, "GLOBAL", source, doc, text=f"row {i}", jurisdictions=[code]
            )
            made.append(chunk)
            await s.execute(
                text(
                    "INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding,"
                    " tsv, tenant_id, jurisdictions, scope_resolution, jurisdiction_mode, lob_codes,"
                    " class_codes, authority_type, authority_rank, corpus_epoch, chunk_state,"
                    " source_confirmed) VALUES (:c, :v, 'm', CAST(:e AS halfvec), to_tsvector('x'),"
                    " 'GLOBAL', ARRAY[:j], 'expanded', 'explicit_inclusion', '{}', '{}',"
                    " 'carrier_published', 10, 1, 'live', false)"
                ),
                {"c": chunk, "v": w.version, "e": unit(rng, -1.0 if texas else 1.0), "j": code},
            )
    return made


async def build_index(engines: Any, version: str) -> str:
    index = f"hnsw_{version}"
    async with plain_session(engines[DbRole.OWNER]) as s:
        await s.execute(
            text(
                f"CREATE INDEX {index} ON vector_store USING hnsw "
                f"((embedding::halfvec({DIM})) halfvec_cosine_ops) WHERE embedding_version = '{version}'"
            )
        )
        await s.execute(text("ANALYZE vector_store"))  # stale stats mislead the planner
    return index


async def control(s: Any, version: str, vector: str) -> tuple[int, str]:
    """The same filtered query with iterative scan OFF: how many rows survive, and the plan used."""
    sql = (
        f"SELECT chunk_id FROM vector_store WHERE tenant_id = 'GLOBAL' AND embedding_version = :v"
        f" AND jurisdictions && ARRAY['US-TX'] ORDER BY embedding::halfvec({DIM}) <=> "
        f"CAST(:q AS halfvec({DIM})) LIMIT {K}"
    )
    params = {"v": version, "q": vector}
    await s.execute(text("SET LOCAL hnsw.iterative_scan = 'off'"))
    rows = (await s.execute(text(sql), params)).all()
    plan = "\n".join(r[0] for r in (await s.execute(text("EXPLAIN " + sql), params)))
    return len(rows), plan


async def cleanup(engines: Any, index: str, version: str, made: list[UUID]) -> None:
    async with plain_session(engines[DbRole.OWNER]) as s:
        await s.execute(text(f"DROP INDEX IF EXISTS {index}"))
    async with plain_session(engines[DbRole.SERVICE]) as s:
        await s.execute(
            text("DELETE FROM vector_store WHERE embedding_version = :v"), {"v": version}
        )
        await s.execute(
            text("DELETE FROM chunk_ledger WHERE chunk_id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": made},
        )


async def test_a_filter_matching_one_percent_of_rows_still_returns_k(
    engines: Any, settings: Settings
) -> None:
    w = await World(engines, settings).build()
    made = await fill(w, engines)
    index = await build_index(engines, w.version)
    q = "[" + ",".join(["1"] + ["0"] * (DIM - 1)) + "]"
    probe = search.Probe("row", q, build_filters(["US-TX"]), w.version, DIM)
    try:
        async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
            # the planner may legitimately prefer an exact bitmap scan + sort for a selective filter
            # (docs/12 spike b); the point here is the index path, so the others are ruled out
            await s.execute(text("SET LOCAL enable_seqscan = off"))
            await s.execute(text("SET LOCAL enable_bitmapscan = off"))
            n, plan = await control(s, w.version, q)
            assert n < K, f"the control found k rows: the test would prove nothing\n{plan}"
            found = await search.fetch_dense(
                s, probe, "GLOBAL", K, exact=False
            )  # turns iterative scan on
        assert len(found) == K and set(found) <= set(made[:MATCHING])
    finally:
        await cleanup(engines, index, w.version, made)


async def test_below_the_threshold_an_exact_scan_is_used_and_ignores_the_index(
    engines: Any, settings: Settings
) -> None:
    """Under `exact_scan_below` live chunks the order is computed for every row: always k when k rows match."""
    from core.retrieval.hybrid import hybrid_search
    from core.retrieval.timing import Timer

    w = await World(engines, settings).build()
    for i in range(8):
        await w.add(
            "g", f"row {i}", "[" + ",".join(["1" if j == i else "0" for j in range(1024)]) + "]"
        )
    probe = w.probe("row", "[" + ",".join(["1" if j == 0 else "0" for j in range(1024)]) + "]")
    async with tenant_session(engines[DbRole.API], TenantContext(w.t["a"])) as s:
        fused = await hybrid_search(s, probe, "GLOBAL", w.settings, Timer())
    assert len(fused) == 8 and fused[0].dense_rank == 1
