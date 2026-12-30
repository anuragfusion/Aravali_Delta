"""One request, two answers from one tenant context: the chunks (retrieval) and the per-state decision
(assemble, then pure resolution). The caller resolved entities and names them; nothing here reads a state,
carrier or class out of the question (ADR 0010 G3). Not a route (20-line rule) and not resolution (no IO)."""

import hmac
import json
from dataclasses import KW_ONLY, dataclass, replace
from datetime import date
from uuid import UUID

from core.assemble import AssembleRequest, assemble
from core.config.settings import Settings
from core.db import AsyncEngine, tenant_session
from core.db.repositories import resolution_inputs as q
from core.db.repositories.search import fetch_chunks
from core.models.context import TenantContext
from core.models.resolution import SopContext
from core.models.resolve import Resolution, Truncated
from core.models.search import Filters, Hit, Order, SearchRequest, SearchResult
from core.resolve import resolve_all
from core.retrieval.scope import RetrievalDeps
from core.retrieval.search import retrieve
from core.retrieval.timing import Timer
from core.retrieval.unconfirmed import Unconfirmed, fetch_places, mark


class ClassCodesNotSupportedError(ValueError):
    """`class_codes` is reserved: no guide prints a code and no crosswalk is verified, so a filter on
    it would always answer empty, and empty reads as a gap (ADR 0029 item 2)."""


@dataclass(frozen=True)
class RetrieveRequest:
    query: str
    jurisdictions: tuple[str, ...] = ()
    carrier_ids: tuple[UUID, ...] = ()
    lob_codes: tuple[str, ...] = ()
    class_label: str | None = None
    class_codes: tuple[str, ...] = ()
    k: int = 8
    include_global: bool = True
    as_of: date | None = None
    # Merge (2026-12-29): keyword-only, so neither is bound by position to the other.
    _: KW_ONLY
    include_unconfirmed: bool = False  # ADR 0059
    order: Order = "state"  # ADR 0083: "topic" ranks the guides naming no states with the matches

    def __post_init__(self) -> None:
        if self.class_codes:
            raise ClassCodesNotSupportedError("class_codes is reserved; send class_label")
        # refuses a bad state, k or order
        SearchRequest(self.query, Filters(self.jurisdictions), self.k, order=self.order)


@dataclass(frozen=True)
class Evidence:
    """The source of one statement or gap. `hit` is None when the chunk was retired between the read
    that decided and the read that cites it: the verdict stays and says so, never uncited (invariant 11)."""

    chunk_id: UUID
    hit: Hit | None


@dataclass(frozen=True)
class Resolved:
    resolution: Resolution
    jurisdictions: tuple[str, ...]
    jurisdiction_basis: str
    cache_token: str
    carriers: tuple[str, ...]
    timings_ms: dict[str, float]
    evidence: dict[str, Evidence]  # statement id (or `chunk:<id>` for a gap) -> its source chunk
    # Where "all states" reaches (states and DC, ADR 0033): unstated chunks come back only there (ADR 0072)
    reach: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Retrieved:
    result: SearchResult
    resolved: Resolved
    unconfirmed: tuple[Unconfirmed, ...] = ()


# VERIFY: an SOP edit moves the token only if it bumps the tenant epoch or changes the rule-id set (docs/verify.md).
def _token(secret: str, tenant_id: str, epochs: dict[str, int], rule_ids: list[str]) -> str:
    """Opaque on purpose, and KEYED: an unsalted hash of small integers can be ground back to GLOBAL's
    counters, which an agency must not learn (docs/02). HMAC with a server secret cannot."""
    blob = json.dumps({"t": tenant_id, "epochs": sorted(epochs.items()), "sop": sorted(rule_ids)})
    key = hmac.digest(secret.encode(), b"aravali.cache_token.v1", "sha256")
    return hmac.new(key, blob.encode(), "sha256").hexdigest()


def _cited(res: Resolution) -> dict[str, str]:
    """Every statement a verdict shows (winner, agreeing, tied, losers, context) and its source chunk, and the
    chunks a gap points at: a verdict or a gap is cited whatever `include_global` did to the chunk list
    (invariant 11). A gap's chunk is keyed `chunk:<id>`: it has no statement."""
    out: dict[str, str] = {}
    gaps = list(res.gaps)
    for m in res.by_lob.values():
        gaps += m.gaps
        for r in m.results:
            f = r.fact
            shown = [f.winner, *f.agreeing, *f.tied, *f.context, *(x.statement for x in f.losers)]
            out.update(
                {x.statement_id: x.source_chunk_id for x in shown if x and x.source_chunk_id}
            )
    out.update({f"chunk:{c}": c for g in gaps for c in g.evidence})
    return out


def evidence_of(chunk_of: dict[str, str], chunks: dict[UUID, Hit]) -> dict[str, Evidence]:
    return {sid: Evidence(UUID(c), chunks.get(UUID(c))) for sid, c in chunk_of.items()}


def with_truncation(res: Resolution, matched: int | None, resolved: int) -> Resolution:
    """A cut is always reported; everything else resolution found stays."""
    if matched is None or matched <= resolved:
        return res
    return replace(res, truncated=Truncated(matched, resolved))


def placement_note(carrier: str | None, res: Resolution) -> tuple[str, str | None]:
    """Why a chunk or row has, or lacks, a placement (invariant 13): `resolved` points at
    `resolution.lines[].results`; anything else says WHY the check did not happen."""
    if carrier is None:
        return ("not_evaluated", "no_carrier")
    if any(carrier in m.matrix for m in res.by_lob.values()):
        return ("resolved", None)
    return ("not_evaluated", "truncated" if res.truncated else "outside_resolution")


def _lob(req: RetrieveRequest) -> str | None:
    """One named line is fetched by name; none or several are fetched whole and resolved per line."""
    return req.lob_codes[0] if len(req.lob_codes) == 1 else None


async def resolve_request(
    engine: AsyncEngine, settings: Settings, ctx: TenantContext, req: RetrieveRequest
) -> Resolved:
    """Assemble and resolve, with no search: what GET /carriers/{id}/appetite returns on its own."""
    timer, on = Timer(), req.as_of or date.today()
    with timer.stage("assemble"):
        b = await assemble(
            engine, ctx,
            AssembleRequest(req.carrier_ids, req.jurisdictions, _lob(req), req.class_label,
                            req.as_of, settings.max_resolved_carriers),
        )  # fmt: skip
    with timer.stage("resolve"):
        ctx_sop = SopContext(on, settings.sop_stale_months)
        res = resolve_all(b, b.carriers, req.lob_codes, req.class_label, ctx_sop)
    res = with_truncation(res, b.matched, len(b.carriers))
    chunk_of = _cited(res)
    searches_all = req.include_global and not req.carrier_ids  # the search can return any carrier
    async with tenant_session(engine, ctx) as sess:
        epochs = await q.fetch_epochs(sess, ctx.tenant_id, b.carriers, searches_all)
        chunks = await fetch_chunks(sess, [UUID(c) for c in set(chunk_of.values())])
    secret = settings.cache_token_secret.get_secret_value() if settings.cache_token_secret else ""
    if not secret:
        raise RuntimeError("cache_token_secret is not set: the cache token cannot be keyed")
    token = _token(secret, ctx.tenant_id, epochs, [r.rule_id for r in b.sop_rules])
    ev = evidence_of(chunk_of, chunks)
    return Resolved(res, b.jurisdictions, b.basis, token, b.carriers, timer.ms, ev, b.reach)


async def retrieve_resolved(
    deps: RetrievalDeps, ctx: TenantContext, req: RetrieveRequest, trace_id: str
) -> Retrieved:
    r = await resolve_request(deps.engine, deps.settings, ctx, req)
    # "no state" is the licensed set, never all states: with none, nothing is searched either
    hits = SearchResult((), {})
    marked: tuple[Unconfirmed, ...] = ()
    if r.jurisdictions:
        wanted = req.include_unconfirmed
        places = await fetch_places(deps.engine, ctx, r.jurisdictions) if wanted else None
        blind = None
        if places and places.by_country:
            blind = Filters((), req.carrier_ids, blind_countries=tuple(places.by_country))
        within = set(r.jurisdictions) <= r.reach  # ADR 0072: never for a territory
        sr = SearchRequest(
            req.query,
            Filters(r.jurisdictions, req.carrier_ids),
            req.k,
            req.include_global,
            unconfirmed=blind,
            with_unstated=within,
            order=req.order,
        )
        hits = await retrieve(deps, ctx, sr, trace_id)
        if places:
            marked = await mark(deps.engine, ctx, hits.unconfirmed, places, req.k)
    return Retrieved(hits, replace(r, timings_ms={**hits.timings_ms, **r.timings_ms}), marked)
