"""One re-enrich or enrich-retry run (ADR 0044): re-baseline's sibling. A module, not a package.

The same order as an ingest: read, then the model calls with no session open, then one transaction.
The bytes are the ones the source's last write stored, re-read by the SAME parser; the reading is
matched to the ledger BEFORE any model is asked, so a reading that is not the ledger's costs nothing.
"""

from datetime import datetime
from uuid import UUID

import structlog

from core.chunking.version import versions_for
from core.db.repositories import ledger
from core.db.repositories import re_enrich as repo
from core.db.session import queue_session
from core.enrichment import version as enrichment_version
from core.enrichment.appetite_rows import attach_appetite
from core.enrichment.embed import embed_new, embedding_identity
from core.enrichment.legend_collect import collect_legend_candidates
from core.enrichment.reference import Context
from core.enrichment.run import Env, KnownHashes, carry_model_output, enrich_all
from core.enrichment.tier1_structural import lexical_text
from core.hashing.apply_re_enrich import apply_re_enrich
from core.hashing.hashes import raw_hash
from core.hashing.re_enrich import match
from core.ingest import IngestDeps, Inputs, _load, _read, derive_chunks
from core.models.context import CallScope
from core.models.ingest import (
    IncomingChunk,
    IngestResult,
    ReEnrichRefused,
    ReEnrichRequest,
    VectorInput,
    Versions,
)
from core.models.runs import RunScope
from core.reader_run import run_reader

log = structlog.get_logger()
MODES = ("re_enrich", "enrich_retry")


async def _todo(  # noqa: PLR0913 - the run, its reading and its clock, by name
    deps: IngestDeps,
    inputs: Inputs,
    chunks: list[IncomingChunk],
    versions: Versions,
    mode: str,
    now: datetime,
) -> dict[int, UUID]:
    """Which chunks to enrich, by index, with the ledger chunk each re-reads: every live one
    (re-enrich), or the failed ones now due, up to the cap (retry). Refused here, before a model call,
    if the reading is not the ledger's."""
    sid, s = inputs.source.source_id, deps.settings
    async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as session:
        live = await ledger.fetch_live_chunks(session, sid)
        failed = await ledger.fetch_failed_enrichments(session, sid)
        stuck = frozenset(await ledger.fetch_quarantined_hashes(session, sid))
        due = await repo.fetch_due_retries(
            session, sid, now, s.enrich_retry_base_seconds, s.enrich_retry_max_chunks
        )
    m = match(live, failed, stuck, chunks, versions)
    if m is None:
        raise ReEnrichRefused(f"{mode}_content_differs")
    if mode == "re_enrich":
        return {i: c.chunk_id for c, i in m.live}
    return {i: c.chunk_id for c, i in m.retry if c.chunk_id in due}


async def _carried(
    deps: IngestDeps, run: RunScope, out: list[IncomingChunk], todo: dict[int, UUID]
) -> list[IncomingChunk]:
    """A re-enrich never asks the model again: what it wrote on the live revision is carried."""
    async with queue_session(deps.engine, deps.queue, run.tenant_id) as session:
        held = await repo.fetch_enrichment_forms(session, list(todo.values()))
    out = list(out)
    for i, chunk_id in todo.items():
        out[i] = carry_model_output(out[i], held[chunk_id])
    return out


async def run_re_enrich(deps: IngestDeps, run: RunScope, mode: str, now: datetime) -> IngestResult:
    """Refusals raise (the caller records them on the run, as for an ingest)."""
    inputs = await _load(deps, run)
    data = await _read(deps, run, inputs.given)
    doc, analysis, chunks = await derive_chunks(deps.settings, data, inputs.authority)
    versions = versions_for(doc)
    todo = await _todo(deps, inputs, chunks, versions, mode, now)
    scope = CallScope(run.tenant_id, str(run.trace_id))
    s = deps.settings
    env = Env(deps.gateway, inputs.ref, Context(country=inputs.country), scope,
              s.classify_batch_size, s.classify_enabled)  # fmt: skip
    redo = (
        mode == "enrich_retry"
    )  # a retry's job is the model call that failed; a re-enrich carries it
    out = await enrich_all(chunks, KnownHashes(), env, list(todo), classify=redo)
    if not redo:
        out = await _carried(deps, run, out, todo)
    enriched, _ = attach_appetite(out, inputs.carrier_name)
    # a silent document's reader rows: stored replies (no model call) and this document's confirmed
    # codes; the reader's row decides `changed` like any other enrichment (ADR 0052)
    reader = await run_reader(deps, inputs, data, doc, enriched)
    enriched = reader.chunks
    log.info("re_enrich.enriched", mode=mode, chunks=len(todo))
    mine = [enriched[i] for i in todo]
    vectors: dict[str, VectorInput] = {}
    if (
        mode == "enrich_retry"
    ):  # a chunk that becomes live needs a vector; a re-enrich carries its own
        vectors = await embed_new(deps.gateway, mine, KnownHashes(), scope, s.embed_batch_size)
    req = ReEnrichRequest(
        run.run_id, inputs.source.source_id, mode, raw_hash(data), tuple(enriched),
        versions, enrichment_version.ENRICHMENT_VERSION, now,
        lexical={c.chunk_hash: lexical_text(c.stable_path, c.text) for c in mine},
        vectors=vectors, embedding=embedding_identity(s), release_of=inputs.given.release_of,
        legend_entries=collect_legend_candidates(
            chunks, [m.legend for m in analysis.matrices if m.legend]
        ) + reader.legend,
        reader_version=reader.reader_version, reader_counts=reader.counts,
    )  # fmt: skip
    async with queue_session(deps.engine, deps.queue, run.tenant_id) as session:
        return await apply_re_enrich(session, req, s)
