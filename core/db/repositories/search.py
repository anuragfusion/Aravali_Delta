"""The retrieval SQL. Filters are applied INSIDE the query, never after it (docs/06): a post-filter
over the top-k would return fewer than k and hide that a filter was selective."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.search import JURISDICTION_BLIND_MODES, NOT_EVALUATED, Filters, Hit

_PLAIN = re.compile(r"[a-z0-9]+")  # a lexeme written into a tsquery as it is (ADR 0078)
Reach = Literal["match", "unstated", "union"]


@dataclass(frozen=True)
class Probe:
    """One scope's question: the query as text and as a vector, under one embedding generation."""

    text: str
    vector: str  # "[0.1,...]"
    filters: Filters
    version: str
    dim: int
    reach: Reach = "match"  # with a jurisdiction filter: which chunks it reaches (_REACH below)


# A blind mode never satisfies the inclusion, even if its (empty) array were somehow non-empty.
_STATED = "(jurisdiction_mode <> ALL(:blind) AND jurisdictions && CAST(:juris AS text[]))"
_EXCEPTS = (
    "jurisdiction_exclusions && CAST(:juris AS text[])"  # ADR 0075: about that state, never in it
)
_BLIND = "jurisdiction_mode = ANY(:blind)"
_REACH: dict[str, str] = {
    "match": f" AND ({_STATED} OR {_EXCEPTS})",
    # ADR 0072: the chunks the filter can never match, asked for apart; ADR 0075: one excepting an asked
    # state is with the matches instead
    "unstated": f" AND {_BLIND} AND NOT ({_EXCEPTS})",
    # ADR 0083: both at once, ranked together. A chunk stated for other states only is in neither, so it
    # is never here (no state is carried to another)
    "union": f" AND ({_STATED} OR {_EXCEPTS} OR {_BLIND})",
}


def _where(f: Filters, reach: Reach = "match") -> tuple[str, dict[str, Any]]:
    sql: str = ""
    p: dict[str, Any] = {}
    if f.jurisdictions:
        sql += _REACH[reach]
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
    where, params = _where(q.filters, q.reach)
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


async def fetch_lexical(
    session: AsyncSession, q: Probe, scope: str, limit: int, words: Sequence[str]
) -> list[UUID]:
    """The recall arm (docs/06): chunks holding ANY of `words` (ADR 0078: the question's informative
    words), most matches first. ts_rank_cd is not BM25; it only has to find the candidates. The words
    are lexemes of plain letters and digits; anything else is never written into the query."""
    plain = [w for w in words if _PLAIN.fullmatch(w)]
    if not plain:
        return []
    where, params = _where(q.filters, q.reach)
    rows = await session.execute(
        text(
            "SELECT chunk_id FROM vector_store, to_tsquery('simple', :tq) AS tq "
            "WHERE tenant_id = :s AND embedding_version = :v AND tsv @@ tq"
            f"{where} ORDER BY ts_rank_cd(tsv, tq) DESC, chunk_id LIMIT :n"
        ),
        {"s": scope, "v": q.version, "tq": " | ".join(plain), "n": limit, **params},
    )
    return [r[0] for r in rows]


async def fetch_query_words(session: AsyncSession, query: str) -> list[str]:
    """The question's lexemes as the chunks' own text was indexed ('english': stemmed, no stop words)."""
    rows = await session.execute(
        text("SELECT unnest(tsvector_to_array(to_tsvector('english', :t)))"), {"t": query}
    )
    return [r[0] for r in rows]


async def fetch_word_stats(
    session: AsyncSession, scope: str, version: str, carrier: UUID | None
) -> tuple[dict[str, int], int]:
    """(lexeme -> chunks holding it, chunks counted) over one scope and version, and one carrier when
    given. The inner query of ts_stat is a string: its values are quoted by the server (format %L)."""
    params = {"s": scope, "v": version, "c": str(carrier) if carrier else None}
    inner = (
        "format('SELECT tsv FROM vector_store WHERE tenant_id = %L AND embedding_version = %L%s', "
        "CAST(:s AS text), CAST(:v AS text), "
        "CASE WHEN CAST(:c AS uuid) IS NULL THEN '' "
        "ELSE format(' AND carrier_id = %L', CAST(:c AS uuid)) END)"
    )
    rows = await session.execute(text(f"SELECT word, ndoc FROM ts_stat({inner})"), params)
    n = await session.scalar(
        text(
            "SELECT count(*) FROM vector_store WHERE tenant_id = :s AND embedding_version = :v "
            "AND (CAST(:c AS uuid) IS NULL OR carrier_id = CAST(:c AS uuid))"
        ),
        params,
    )
    return {r[0]: int(r[1]) for r in rows}, int(n or 0)


async def fetch_chunks(session: AsyncSession, ids: list[UUID]) -> dict[UUID, Hit]:
    """Text and citation come from the LEDGER, so a retired chunk is never served from a cache of
    ids (docs/06). A chunk that is no longer live is simply absent."""
    rows = await session.execute(
        text(
            "SELECT chunk_id, text, display_path, source_id, last_seen_document_id, page_start,"
            " authority_type, authority_rank, jurisdiction_mode, jurisdictions,"
            " effective_date, effective_date_is_inferred, (SELECT carrier_id FROM vector_store"
            " WHERE chunk_id = chunk_ledger.chunk_id LIMIT 1), jurisdiction_exclusions FROM chunk_ledger"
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
            tuple(r[13] or ()),
        )
        for r in rows
    }
