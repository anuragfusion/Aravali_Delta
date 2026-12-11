"""The retrieval SQL. Filters are applied INSIDE the query, never after it (docs/06): a post-filter
over the top-k would return fewer than k and hide that a filter was selective."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.search import JURISDICTION_BLIND_MODES, NOT_EVALUATED, Filters, Hit


@dataclass(frozen=True)
class Probe:
    """One scope's question: the query as text and as a vector, under one embedding generation."""

    text: str
    vector: str  # "[0.1,...]"
    filters: Filters
    version: str
    dim: int
    unstated: bool = (
        False  # ADR 0052: the chunks no jurisdiction filter can match, instead of the match
    )


def _where(f: Filters, unstated: bool = False) -> tuple[str, dict[str, Any]]:
    sql: str = ""
    p: dict[str, Any] = {}
    if f.jurisdictions and unstated:
        # ADR 0052: the chunks this filter can never match, asked for apart; never mixed with a match
        sql += " AND jurisdiction_mode = ANY(:blind)"
        p["blind"] = list(JURISDICTION_BLIND_MODES)
    elif f.jurisdictions:
        # a blind mode never satisfies this, even if its (empty) array were somehow non-empty
        sql += " AND jurisdiction_mode <> ALL(:blind) AND jurisdictions && CAST(:juris AS text[])"
        p["blind"] = list(JURISDICTION_BLIND_MODES)
        p["juris"] = list(f.jurisdictions)
    if f.blind_countries:  # ADR 0059; a chunk with no carrier has no country, so it stays out
        sql += (
            " AND jurisdiction_mode = ANY(:blind) AND carrier_id IN"
            " (SELECT carrier_id FROM carriers WHERE country = ANY(CAST(:countries AS text[])))"
        )
        p["blind"] = list(JURISDICTION_BLIND_MODES)
        p["countries"] = list(f.blind_countries)
    if f.carrier_ids:
        sql += " AND carrier_id = ANY(CAST(:carriers AS uuid[]))"
        p["carriers"] = list(f.carrier_ids)
    if f.class_codes:
        sql += " AND class_codes && CAST(:classes AS text[])"
        p["classes"] = list(f.class_codes)
    return sql, p


async def fetch_carrier_countries(session: AsyncSession, ids: list[UUID]) -> dict[UUID, str]:
    rows = await session.execute(
        text(
            "SELECT carrier_id, country FROM carriers WHERE carrier_id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": ids},
    )
    return {r[0]: str(r[1]) for r in rows}


async def fetch_titled_sources(session: AsyncSession, ids: list[UUID]) -> set[UUID]:
    """Sources whose document title names its states: their chunks took the title's (ADR 0059)."""
    rows = await session.execute(
        text(
            "SELECT DISTINCT source_id FROM chunk_ledger WHERE mode_inherited AND state = 'live'"
            " AND source_id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": ids},
    )
    return {r[0] for r in rows}


async def count_scope(session: AsyncSession, scope: str, version: str) -> int:
    n = await session.scalar(
        text("SELECT count(*) FROM vector_store WHERE tenant_id = :s AND embedding_version = :v"),
        {"s": scope, "v": version},
    )
    return int(n or 0)


# VERIFY: the planner may prefer an exact scan to HNSW for a selective filter (docs/verify.md)
async def fetch_dense(
    session: AsyncSession, q: Probe, scope: str, limit: int, exact: bool
) -> list[UUID]:
    """Nearest by cosine. With an HNSW index, `relaxed_order` iterative scan keeps scanning until k
    rows pass the filter; without one (or `exact`) the order is computed for every row in scope."""
    await session.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    where, params = _where(q.filters, q.unstated)
    dim = int(q.dim)  # a number from settings, never from a request
    dist = f"embedding::halfvec({dim}) <=> CAST(:q AS halfvec({dim}))"
    order = f"({dist}) + 0" if exact else dist  # "+ 0" keeps the planner off the index
    rows = await session.execute(
        text(
            "SELECT chunk_id FROM vector_store WHERE tenant_id = :s AND embedding_version = :v"
            f"{where} ORDER BY {order}, chunk_id LIMIT :n"
        ),
        {"s": scope, "v": q.version, "q": q.vector, "n": limit, **params},
    )
    return [r[0] for r in rows]


async def fetch_lexical(session: AsyncSession, q: Probe, scope: str, limit: int) -> list[UUID]:
    """The recall arm. ts_rank_cd is not BM25 (docs/06); it only has to find the candidates."""
    where, params = _where(q.filters, q.unstated)
    rows = await session.execute(
        text(
            "SELECT chunk_id FROM vector_store, websearch_to_tsquery('english', :t) AS tq "
            "WHERE tenant_id = :s AND embedding_version = :v AND tsv @@ tq"
            f"{where} ORDER BY ts_rank_cd(tsv, tq) DESC, chunk_id LIMIT :n"
        ),
        {"s": scope, "v": q.version, "t": q.text, "n": limit, **params},
    )
    return [r[0] for r in rows]


async def fetch_chunks(session: AsyncSession, ids: list[UUID]) -> dict[UUID, Hit]:
    """Text and citation come from the LEDGER, so a retired chunk is never served from a cache of
    ids (docs/06). A chunk that is no longer live is simply absent."""
    rows = await session.execute(
        text(
            "SELECT chunk_id, text, display_path, source_id, last_seen_document_id, page_start,"
            " authority_type, authority_rank, jurisdiction_mode, jurisdictions,"
            " effective_date, effective_date_is_inferred, (SELECT carrier_id FROM vector_store"
            " WHERE chunk_id = chunk_ledger.chunk_id LIMIT 1) FROM chunk_ledger"
            " WHERE chunk_id = ANY(CAST(:ids AS uuid[])) AND state = 'live'"
        ),
        {"ids": ids},
    )
    return {
        r[0]: Hit(
            r[0],
            "",
            0.0,
            None,
            None,
            r[1],
            r[2],
            r[3],
            r[4],
            r[5],
            r[6],
            r[7],
            r[8],
            tuple(r[9]),
            NOT_EVALUATED,
            NOT_EVALUATED,
            r[10],
            bool(r[11]),
            r[12],
        )
        for r in rows
    }
