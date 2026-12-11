"""One re-enrich or enrich-retry run (ADR 0044): re-baseline's sibling. A module, not a package.

The same order as an ingest: read, then the model calls with no session open, then one transaction.
The bytes are the ones the source's last write stored, re-read by the SAME parser; the reading is
matched to the ledger BEFORE any model is asked, so a reading that is not the ledger's costs nothing.
The reader's section chunks (ADR 0053) are matched after the reader has read (from stored replies,
no model call, unless the reader version moved): a reading whose sections are not the ledger's is
refused `<mode>_content_differs`, and a re-baseline applies it.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

import structlog

from core.chunking.version import versions_for
from core.db.repositories import ledger
from core.db.repositories import re_enrich as repo
from core.db.session import queue_session
from core.enrichment import version as enrichment_version
from core.enrichment.appetite_rows import pattern_drafts
from core.enrichment.embed import embed_new, embedding_identity
from core.enrichment.guide_label import guide_label
from core.enrichment.legend_collect import collect_legend_candidates
from core.enrichment.reader_ingest import is_section_slot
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
    LiveChunk,
    ReEnrichRefused,
    ReEnrichRequest,
    VectorInput,
    Versions,
)
from core.models.runs import RunScope
from core.reader_run import run_reader

log = structlog.get_logger()
MODES = ("re_enrich", "enrich_retry")


@dataclass(frozen=True)
class _Held:
    """What the ledger holds for the source, read once before any model call."""

    live: list[LiveChunk]
    failed: list[LiveChunk]
    stuck: frozenset[str]
    due: Mapping[UUID, int]

    def without_sections(self) -> "_Held":
        """The ledger minus the reader's section chunks: what the prose reading alone must match."""
        keep = [c for c in self.live if not is_section_slot(c.slot_key)]
        tried = [c for c in self.failed if not is_section_slot(c.slot_key)]
        return replace(self, live=keep, failed=tried)


async def _held(deps: IngestDeps, inputs: Inputs, now: datetime) -> _Held:
    sid, s = inputs.source.source_id, deps.settings
    async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as session:
        live = await ledger.fetch_live_chunks(session, sid)
        failed = await ledger.fetch_failed_enrichments(session, sid)
        stuck = frozenset(await ledger.fetch_quarantined_hashes(session, sid))
        due = await repo.fetch_due_retries(
            session, sid, now, s.enrich_retry_base_seconds, s.enrich_retry_max_chunks
        )
    return _Held(list(live), list(failed), stuck, due)


def _todo(
    held: _Held, chunks: list[IncomingChunk], versions: Versions, mode: str
) -> dict[int, UUID]:
    """Which chunks to enrich, by index, with the ledger chunk each re-reads: every live one
    (re-enrich), or the failed ones now due, up to the cap (retry). Refused if the reading is not the
    ledger's."""
    m = match(held.live, held.failed, held.stuck, chunks, versions)
    if m is None:
        raise ReEnrichRefused(f"{mode}_content_differs")
    if mode == "re_enrich":
        return {i: c.chunk_id for c, i in m.live}
    return {i: c.chunk_id for c, i in m.retry if c.chunk_id in held.due}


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


@dataclass(frozen=True)
class _Pass:
    deps: IngestDeps
    run: RunScope
    env: Env
    redo: bool  # a retry's job is the model call that failed; a re-enrich carries it

    async def enrich(
        self, chunks: list[IncomingChunk], todo: dict[int, UUID]
    ) -> list[IncomingChunk]:
        out = await enrich_all(chunks, KnownHashes(), self.env, list(todo), classify=self.redo)
        return out if self.redo or not todo else await _carried(self.deps, self.run, out, todo)


async def run_re_enrich(deps: IngestDeps, run: RunScope, mode: str, now: datetime) -> IngestResult:
    """Refusals raise (the caller records them on the run, as for an ingest)."""
    inputs = await _load(deps, run)
    data = await _read(deps, run, inputs.given)
    doc, analysis, chunks = await derive_chunks(deps.settings, data, inputs.authority)
    versions = versions_for(doc)
    held = await _held(deps, inputs, now)
    # the prose reading is matched BEFORE any model is asked (ADR 0044); the reader's section chunks
    # can be matched only once it has read (ADR 0053)
    todo = _todo(held.without_sections(), chunks, versions, mode)
    s = deps.settings
    env = Env(deps.gateway, inputs.ref, Context(country=inputs.country),
              CallScope(run.tenant_id, str(run.trace_id)), s.classify_batch_size, s.classify_enabled)  # fmt: skip
    step = _Pass(deps, run, env, mode == "enrich_retry")
    enriched = pattern_drafts(
        await step.enrich(chunks, todo), inputs.carrier_name, switched=inputs.source.reader_switched
    )
    # a silent document's reader rows: stored replies (no model call) and this document's confirmed
    # codes; the reader's row decides `changed` like any other enrichment (ADR 0052)
    reader = await run_reader(deps, inputs, data, doc, enriched)
    every = [*reader.chunks, *reader.sections]
    todo = _todo(held, every, versions, mode)  # the whole reading, sections too, is the ledger's
    every = await step.enrich(every, {i: c for i, c in todo.items() if i >= len(reader.chunks)})
    log.info("re_enrich.enriched", mode=mode, chunks=len(todo), sections=len(reader.sections))
    mine = [every[i] for i in todo]
    vectors: dict[str, VectorInput] = {}
    if step.redo:  # a chunk that becomes live needs a vector; a re-enrich carries its own
        label = guide_label(inputs.carrier_name, enriched)  # ADR 0053: the same label as at ingest
        vectors = await embed_new(
            deps.gateway, mine, KnownHashes(), env.scope, s.embed_batch_size, label
        )
    req = ReEnrichRequest(
        run.run_id, inputs.source.source_id, mode, raw_hash(data), tuple(every),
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
