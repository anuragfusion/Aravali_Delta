"""One ingestion run, from a run id to an applied delta (docs/04, docs/13). A module, not a package.

The job payload is the run id and nothing else. Scope, source and the object key are read from the
run row; the authority of the content comes from the run's scope and the source's type, never from
the document and never from a model (invariants 12, 18, 19). The order is fixed:

  1. a short read session: scope, source, reference data, what the ledger already holds;
  2. no session open: read the bytes, parse, chunk, enrich (the only model calls); on a silent
     GLOBAL document the page reader too, with its own short read and store sessions (core/reader_run),
     and its section chunks (ADR 0053) enriched and embedded like every other chunk;
  3. one transaction: the delta engine applies the result.
"""

import asyncio
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import structlog

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.pipeline import read_pdf
from core.chunking.shape import detect_shapes
from core.chunking.version import versions_for
from core.config.settings import Settings
from core.db import AsyncEngine, plain_session
from core.db.repositories import ledger, runs
from core.db.repositories.reference import (
    fetch_carrier_country,
    fetch_carrier_name,
    fetch_reference,
)
from core.db.repositories.sources import fetch_source
from core.db.session import queue_session
from core.enrichment import version as enrichment_version
from core.enrichment.appetite_rows import pattern_drafts
from core.enrichment.decline import can_express_decline, legend_entries
from core.enrichment.embed import embed_new, embedding_identity
from core.enrichment.guide_label import guide_label
from core.enrichment.legend_candidates import LegendCandidate
from core.enrichment.legend_collect import collect_legend_candidates
from core.enrichment.reference import Context
from core.enrichment.run import Env, KnownHashes, enrich_all, not_in_ledger
from core.hashing.apply import SourceBusyError, ingest
from core.hashing.hashes import content_hash, raw_hash
from core.models.context import GLOBAL, CallScope
from core.models.ingest import (
    DuplicateBytesError,
    IncomingChunk,
    IngestRequest,
    IngestResult,
    RebaselineRefused,
    ReEnrichRefused,
    SourceRow,
    VectorInput,
)
from core.models.reference import Reference
from core.models.runs import Queue, RunInput, RunScope, ScopeError, check_run_scope
from core.models.shape import PageShape
from core.observability.trace import bind_trace
from core.storage.ports import ObjectStore


class IngestRefused(Exception):  # noqa: N818 - a refusal, not a fault: recorded, never retried
    """The run cannot be applied and retrying will not change that. `code` is recorded on the run."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


log = structlog.get_logger()


@dataclass
class IngestDeps:
    queue: Queue
    engine: AsyncEngine
    gateway: Any  # LlmGateway: llm_classify is all enrichment calls
    store: ObjectStore
    settings: Settings


@dataclass(frozen=True)
class Inputs:
    run: RunScope
    given: RunInput
    source: SourceRow
    authority: str
    ref: Reference
    country: str | None
    known: KnownHashes
    carrier_name: str | None = None


# VERIFY: a tenant upload gets no authority; email is carrier_to_agency (docs/verify.md)
def authority_for(tenant_id: str, source_type: str) -> str:
    """Whose content this is, from where the run came from. Never assigned on a guess: a tenant
    upload may be the agency's own SOP (rank 100) or a carrier's public PDF a producer added, and
    giving the second one the first one's authority is the trap PLAN section 3 names. So an upload
    gets none, and the run is refused before any byte is read."""
    if tenant_id == GLOBAL:
        return "carrier_published"
    if source_type == "email":
        return "carrier_to_agency"  # quarantined until a human confirms it (invariant 19)
    raise IngestRefused(f"unsupported_authority: {source_type}")


async def _load(deps: IngestDeps, run: RunScope) -> Inputs:
    async with queue_session(deps.engine, deps.queue, run.tenant_id) as s:
        given = await runs.fetch_run_input(s, run.run_id)
        if given is None or given.source_id is None:
            raise IngestRefused("run_has_no_source")
        source = await fetch_source(s, given.source_id)
        if source is None or source.tenant_id != run.tenant_id:  # RLS hides it; this says so too
            raise IngestRefused("source_not_found")
        authority = authority_for(run.tenant_id, source.source_type)
        country = await fetch_carrier_country(s, source.carrier_id) if source.carrier_id else None
        name = await fetch_carrier_name(s, source.carrier_id) if source.carrier_id else None
        live = Counter(c.chunk_hash for c in await ledger.fetch_live_chunks(s, source.source_id))
        stuck = frozenset(await ledger.fetch_quarantined_hashes(s, source.source_id))
        ref = await fetch_reference(s)
    return Inputs(run, given, source, authority, ref, country, KnownHashes(live, stuck), name)


async def _read(deps: IngestDeps, run: RunScope, given: RunInput) -> bytes:
    """The size is asked of the store first: an oversized object is refused without being pulled."""
    limit = deps.settings.max_pdf_bytes
    if await deps.store.size(run.tenant_id, given.object_key) > limit:
        raise IngestRefused("too_large")
    data = await deps.store.get(run.tenant_id, given.object_key)
    if len(data) > limit:  # the object changed between the two calls
        raise IngestRefused("too_large")
    return data


@dataclass(frozen=True)
class Prepared:
    doc: Any
    chunks: list[IncomingChunk]
    vectors: dict[str, VectorInput]
    can_express_decline: bool | None = None
    shapes: tuple[PageShape, ...] = ()
    legend_entries: tuple[LegendCandidate, ...] = ()
    reader_version: str | None = None  # the page reader ran (ADR 0052); None: its gate was closed
    reader_counts: Mapping[str, int] | None = None


def _since(t: float) -> float:
    return round(time.monotonic() - t, 1)


async def derive_chunks(
    settings: Settings, data: bytes, authority: str
) -> tuple[Any, Any, list[Any]]:
    """Bytes to chunks, with the refusals: the ONE path the worker and the re-derivation share."""
    t = time.monotonic()
    log.info("ingest.stage", stage="parse", state="start", bytes=len(data))
    doc, analysis = await asyncio.to_thread(read_pdf, data)  # blocking: LiteParse and a render
    log.info("ingest.stage", stage="parse", state="done", pages=len(doc.pages), s=_since(t))
    # VERIFY: the page limit is checked after parsing, the byte limit before (docs/verify.md)
    if len(doc.pages) > settings.max_pdf_pages:
        raise IngestRefused("too_many_pages")
    chunks = chunk_document(doc, analysis, ChunkConfig(authority), boilerplate(doc))
    if not chunks:
        raise IngestRefused("no_chunks")
    log.info("ingest.stage", stage="chunk", state="done", chunks=len(chunks), s=_since(t))
    return doc, analysis, chunks


async def _prepare(deps: IngestDeps, data: bytes, inputs: Inputs) -> Prepared:
    doc, analysis, chunks = await derive_chunks(deps.settings, data, inputs.authority)
    scope = CallScope(inputs.run.tenant_id, str(inputs.run.trace_id))
    env = Env(
        deps.gateway,
        inputs.ref,
        Context(country=inputs.country),
        scope,
        deps.settings.classify_batch_size,
        deps.settings.classify_enabled,
    )
    t = time.monotonic()
    enriched = await enrich_all(chunks, inputs.known, env)
    log.info("ingest.stage", stage="enrich", state="done", s=_since(t))
    enriched = pattern_drafts(  # skipped cells: nothing is written
        enriched, inputs.carrier_name, switched=inputs.source.reader_switched
    )
    from core.reader_run import run_reader  # late: it imports this module

    reader = await run_reader(deps, inputs, data, doc, enriched)  # silent documents only
    enriched = [*reader.chunks, *reader.sections]  # section chunks enriched as every new chunk
    if reader.sections:
        new = [i for i in not_in_ledger(enriched, inputs.known) if i >= len(reader.chunks)]
        enriched = await enrich_all(enriched, inputs.known, env, new)
    # An embedding outage raises here, before the transaction: nothing is written (ADR 0003).
    t = time.monotonic()
    log.info("ingest.stage", stage="embed", state="start")
    label = guide_label(inputs.carrier_name, enriched)  # ADR 0053
    vectors = await embed_new(
        deps.gateway, enriched, inputs.known, scope, deps.settings.embed_batch_size, label
    )
    log.info("ingest.stage", stage="embed", state="done", vectors=len(vectors), s=_since(t))
    decline = can_express_decline(legend_entries(analysis.matrices, inputs.carrier_name))
    entries = collect_legend_candidates(chunks, [m.legend for m in analysis.matrices if m.legend])
    return Prepared(
        doc, enriched, vectors, decline, _shapes(doc, analysis), entries + reader.legend,
        reader.reader_version, reader.counts,
    )  # fmt: skip


def _shapes(doc: Any, analysis: Any) -> tuple[PageShape, ...]:
    cl = analysis.class_list
    return detect_shapes(
        [p.number for p in doc.pages],
        frozenset(m.page for m in analysis.matrices),
        cl.page if cl is not None else None,
    )


def _request(
    data: bytes, prepared: Prepared, inputs: Inputs, deps: IngestDeps, now: datetime
) -> IngestRequest:
    v = versions_for(prepared.doc)
    body = "|".join(c.chunk_hash for c in prepared.chunks)  # boilerplate never counts as a change
    return IngestRequest(
        inputs.run.run_id,
        inputs.source.source_id,
        raw_hash(data),
        content_hash(body),
        tuple(prepared.chunks),
        v.parser,
        v.normaliser,
        now,
        vectors=prepared.vectors,
        embedding=embedding_identity(deps.settings),
        can_express_decline=prepared.can_express_decline,
        release_of=inputs.given.release_of,
        rebaseline=inputs.given.effective_mode == "rebaseline",  # a release re-reads as it halted
        enrichment_version=enrichment_version.ENRICHMENT_VERSION,
        shapes=prepared.shapes,
        legend_entries=prepared.legend_entries,
        reader_version=prepared.reader_version,
        reader_counts=prepared.reader_counts,
    )


TIMEOUT = "timeout"
RE_ENRICH = ("re_enrich", "enrich_retry")


async def _kind(deps: IngestDeps, run: RunScope) -> str | None:
    """What the run does: its mode, or for a release the mode of the run it releases (ADR 0044)."""
    async with queue_session(deps.engine, deps.queue, run.tenant_id) as s:
        given = await runs.fetch_run_input(s, run.run_id)
    return None if given is None else given.released_mode or given.mode


async def _record_error(deps: IngestDeps, run: RunScope, reason: str) -> None:
    async with queue_session(deps.engine, deps.queue, run.tenant_id) as s:
        await runs.touch_run_error(s, run.run_id, reason)


async def run_ingest(deps: IngestDeps, run_id: UUID, now: datetime | None = None) -> IngestResult:
    """Apply one run. A wrong queue or a missing run raises ScopeError and records nothing (the
    scope itself cannot be trusted). A refusal is recorded as an `error` with its code and returned,
    not raised: retrying cannot help. Anything unexpected is recorded by class name only (never
    document text) and re-raised so the queue retries."""
    async with plain_session(deps.engine) as s:
        run = await runs.fetch_run_scope(s, run_id)
    if run is None:
        raise ScopeError(f"run {run_id} not found")
    check_run_scope(deps.queue, run)
    bind_trace(str(run.trace_id), run.tenant_id)
    try:
        kind = await _kind(deps, run)
        if kind in RE_ENRICH:  # the sibling, ADR 0044 (imported late: it imports this module)
            from core.re_enrich import run_re_enrich

            return await run_re_enrich(deps, run, kind, now or datetime.now(UTC))
        inputs = await _load(deps, run)
        structlog.contextvars.bind_contextvars(source_id=str(inputs.source.source_id))
        log.info("ingest.stage", stage="load", state="done", run_id=str(run_id))
        data = await _read(deps, run, inputs.given)
        log.info("ingest.stage", stage="read", state="done")
        prepared = await _prepare(deps, data, inputs)
        request = _request(data, prepared, inputs, deps, now or datetime.now(UTC))
        async with queue_session(deps.engine, deps.queue, run.tenant_id) as s:
            log.info("ingest.stage", stage="apply", state="start", chunks=len(request.chunks))
            result = await ingest(s, request, deps.settings)
            log.info("ingest.stage", stage="apply", state="done", outcome=result.outcome)
            return result
    except (IngestRefused, DuplicateBytesError, RebaselineRefused, ReEnrichRefused) as refusal:
        await _record_error(deps, run, refusal.code)
        return IngestResult("error", halt_reason=refusal.code)
    except SourceBusyError:
        raise  # another crawl holds the source: nothing is wrong, try again later
    except Exception as exc:
        await _record_error(deps, run, f"unexpected: {type(exc).__name__}")
        raise


async def run_ingest_bounded(deps: IngestDeps, run_id: UUID, seconds: float) -> IngestResult:
    """`run_ingest` with its own deadline. When the queue cancels a task, `CancelledError` is not an
    `Exception`, so `run_ingest` records nothing and the run reads `pending` forever. A deadline of our
    own, a margin before the queue's, ends the run as `error: timeout` instead. Nothing is stored (a
    failed run is not a change) and the queue is not asked to retry: it would only time out again."""
    try:
        async with asyncio.timeout(seconds):
            return await run_ingest(deps, run_id)
    except TimeoutError:
        async with plain_session(deps.engine) as s:
            run = await runs.fetch_run_scope(s, run_id)
        if run is None:
            raise
        await _record_error(deps, run, TIMEOUT)
        return IngestResult("error", halt_reason=TIMEOUT)
