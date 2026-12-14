"""Dense and lexical search over ONE scope, fused by reciprocal rank (docs/06).

Not score averaging: cosine distance and ts_rank are not on comparable scales, and normalising them
is a source of silent ranking drift. Rank fusion needs only the order each arm produced.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import Settings
from core.db.repositories import search
from core.db.repositories.search import Probe
from core.retrieval.lexical import StatsCache, WordStats, informative
from core.retrieval.timing import Timer


@dataclass(frozen=True)
class Fused:
    chunk_id: UUID
    score: float
    dense_rank: int | None
    lexical_rank: int | None


def rrf(rankings: Sequence[Sequence[UUID]], k: int = 60) -> dict[UUID, float]:
    """score(d) = sum over arms of 1 / (k + rank), rank starting at 1. An id missing from an arm
    simply earns nothing from it."""
    scores: dict[UUID, float] = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] += 1.0 / (k + rank)
    return dict(scores)


def _fuse(dense: list[UUID], lexical: list[UUID], k: int) -> list[Fused]:
    scores = rrf([dense, lexical], k)
    d = {c: i for i, c in enumerate(dense, start=1)}
    lx = {c: i for i, c in enumerate(lexical, start=1)}
    ordered = sorted(scores, key=lambda c: (-scores[c], str(c)))  # equal scores: a stable order
    return [Fused(c, scores[c], d.get(c), lx.get(c)) for c in ordered]


_STATS: dict[
    float, StatsCache
] = {}  # one cache per configured lifetime: in effect, one per process


async def _informative_words(
    session: AsyncSession, q: Probe, scope: str, cfg: Settings
) -> list[str]:
    """ADR 0058: the question's words that tell the searched chunks apart, counted over the one carrier
    asked for (its own boilerplate is what drowns its class names), else over the whole scope."""
    cache = _STATS.setdefault(cfg.lexical_stats_seconds, StatsCache(cfg.lexical_stats_seconds))
    carrier = q.filters.carrier_ids[0] if len(q.filters.carrier_ids) == 1 else None
    key = (scope, q.version, carrier)
    stats = cache.get(key)
    if stats is None:
        ndoc, chunks = await search.fetch_word_stats(session, scope, q.version, carrier)
        stats = WordStats(ndoc, chunks)
        cache.put(key, stats)
    return informative(
        await search.fetch_query_words(session, q.text), stats, cfg.lexical_common_share
    )


# VERIFY: exact scan below 10,000 chunks per scope, RRF k=60, 50 candidates per arm (docs/verify.md)
async def hybrid_search(
    session: AsyncSession, q: Probe, scope: str, cfg: Settings, timer: Timer
) -> list[Fused]:
    """One scope, one session. Below `exact_scan_below` live chunks the order is computed exactly."""
    n = cfg.retrieval_candidates
    exact = await search.count_scope(session, scope, q.version) < cfg.exact_scan_below
    with timer.stage(f"dense.{scope}"):
        dense = await search.fetch_dense(session, q, scope, n, exact)
    with timer.stage(f"lexical.{scope}"):
        words = await _informative_words(session, q, scope, cfg)
        lexical = await search.fetch_lexical(session, q, scope, n, words)
    with timer.stage(f"fuse.{scope}"):
        return _fuse(dense, lexical, cfg.rrf_k)
