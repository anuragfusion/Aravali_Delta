"""Gates 0-3 applied in ONE transaction (docs/04). No model is called here: parsing, enrichment
and embedding happened before the caller opened the session.

A halted run stores nothing but its own record and the source's `halted` status. A replacement
that is quarantined never retires its predecessor. Nothing is ever deleted.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import Settings
from core.db.repositories import appetite as appetite_repo
from core.db.repositories import documents as docs
from core.db.repositories import ledger, vectors
from core.db.repositories import legend as legend_repo
from core.db.repositories import release as release_repo
from core.db.repositories import runs as run_repo
from core.db.repositories import sources as src
from core.enrichment.legend_candidates import LegendCandidate
from core.hashing.delta import check_absence_halt, compute_delta
from core.hashing.rebaseline import rebaseline_refusal
from core.hashing.retirement import advance_absence
from core.hashing.rows_fell import check_rows_halt
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.ingest import (
    AbsenceDecision,
    AbsencePolicy,
    Delta,
    DeltaConfig,
    DocumentRow,
    DuplicateBytesError,
    HaltForReview,
    IncomingChunk,
    IngestRequest,
    IngestResult,
    LiveChunk,
    NewChunk,
    NewDocument,
    RebaselineRefused,
    RunResult,
    SourceRow,
    VectorInput,
    Versions,
    initial_state,
)
from core.models.release import COUNT_KEYS


async def write_legend_entries(
    session: AsyncSession, source: SourceRow, document_id: UUID, entries: Sequence[LegendCandidate]
) -> None:
    """Level NULL, in the run's own transaction (ADR 0050). GLOBAL only: a tenant document has none.
    A repeat is a no-op (UNIQUE NULLS NOT DISTINCT), so the same document never doubles."""
    if source.tenant_id == GLOBAL:
        await legend_repo.insert_legend_entries(session, document_id, entries)


class SourceBusyError(RuntimeError):
    """Another crawl holds this source's lock. Retry later; never run two at once."""


@dataclass
class _Run:
    session: AsyncSession
    req: IngestRequest
    source: SourceRow
    settings: Settings
    document_id: UUID = field(default_factory=uuid7)
    versions: Versions = field(init=False)
    quarantined: set[str] = field(default_factory=set)
    inserted: int = 0
    retired: int = 0
    touched: int = 0
    leftovers: int = 0
    live_new: list[tuple[UUID, VectorInput]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.versions = Versions(self.req.parser_version, self.req.normaliser_version)


def _state(r: "_Run", chunk: IncomingChunk) -> tuple[str, str | None]:
    """The state this chunk will be written in. Live needs a vector AND the embedding that made it."""
    has_vector = r.req.embedding is not None and chunk.chunk_hash in r.req.vectors
    return initial_state(chunk, has_vector)


async def _insert(r: _Run, chunk: IncomingChunk, lineage: UUID, revision: int) -> tuple[UUID, str]:
    state, reason = _state(r, chunk)
    if state == "quarantined" and chunk.chunk_hash in r.quarantined:
        return uuid7(), "skipped"  # already quarantined by an earlier crawl: no duplicate row
    chunk_id = uuid7()
    new = NewChunk(
        r.source.tenant_id,
        r.source.source_id,
        r.document_id,
        chunk_id,
        lineage,
        revision,
        chunk,
        state,
        reason,
        r.versions,
        r.req.now,
        r.req.enrichment_version,
    )
    await ledger.insert_chunk(r.session, new)
    await ledger.touch_retire_failed_attempts(r.session, new)
    if chunk.appetite and r.source.carrier_id is not None:  # a row needs a carrier; no guess
        await appetite_repo.insert_appetite_rows(r.session, new, r.source.carrier_id)
    if state == "live":
        r.live_new.append((chunk_id, r.req.vectors[chunk.chunk_hash]))
    if state == "quarantined" and not (reason or "").startswith("enrichment_"):
        r.quarantined.add(chunk.chunk_hash)
    r.inserted += 1
    return chunk_id, state


async def _replace(r: _Run, old: LiveChunk, new: IncomingChunk) -> None:
    if _state(r, new)[0] == "quarantined":  # never retire on a quarantined replacement
        await _insert(r, new, old.lineage_id, old.revision + 1)
        await ledger.touch_stale(r.session, [old.chunk_id])
        return
    await vectors.delete_vectors(r.session, [old.chunk_id])  # the index never outlives `live`
    await ledger.touch_retire(r.session, old.chunk_id, r.req.now)  # frees the live slot first
    new_id, _ = await _insert(r, new, old.lineage_id, old.revision + 1)
    await ledger.touch_link_successor(r.session, old.chunk_id, new_id)
    r.retired += 1


def _decide(r: _Run, chunk: LiveChunk) -> AbsenceDecision:
    s = r.settings
    policy = AbsencePolicy(timedelta(seconds=s.crawl_interval_seconds), s.retire_confirmations)
    decision = advance_absence(chunk, r.req.now, r.versions, policy, r.source.is_upload)
    if r.req.rebaseline:  # a new chunker is the least trusted moment to drop content (ADR 0040)
        v = r.versions
        decision = AbsenceDecision("record", 1, r.req.now, v.parser, v.normaliser)
    return decision


async def _absence(r: _Run, chunk: LiveChunk, decision: AbsenceDecision | None = None) -> None:
    decision = decision or _decide(r, chunk)
    if decision.action == "retire":
        await vectors.delete_vectors(r.session, [chunk.chunk_id])
        await ledger.touch_retire(r.session, chunk.chunk_id, r.req.now)
        r.retired += 1
    elif decision.action == "record":
        await ledger.touch_absence(r.session, chunk.chunk_id, decision)


def _epoch_scope(source: SourceRow) -> str:
    if source.tenant_id != GLOBAL:
        return source.tenant_id
    return f"GLOBAL:{source.carrier_id or '*'}"


async def _finish(
    r: _Run, outcome: str, reason: str | None = None, proposed: dict[str, int] | None = None
) -> IngestResult:
    await run_repo.touch_run_result(
        r.session,
        RunResult(
            r.req.run_id,
            r.source.source_id,
            outcome,
            r.versions,
            reason,
            proposed,
            r.req.enrichment_version,
            (r.inserted, r.retired, r.leftovers),
            r.req.reader_version,
            r.req.reader_counts,
        ),  # fmt: skip
    )
    return IngestResult(outcome, r.inserted, r.retired, r.touched, reason)


async def _unchanged(r: _Run, live: list[LiveChunk]) -> IngestResult:
    """Gates 0-2. A 304 or an unchanged hash is positive evidence the document is the same, so it
    confirms the continued absence of chunks already pending retirement (docs/04, Gate 0)."""
    decided = [(c, _decide(r, c)) for c in live if c.pending_retire_count > 0]
    s = r.settings
    cfg = DeltaConfig(s.halt_fraction, s.halt_min_live_chunks, r.req.release_of is not None)
    try:  # the 30% rule holds here too: this path has no delta, so it asks before it retires
        check_absence_halt(sum(d.action == "retire" for _, d in decided), len(live), cfg)
    except HaltForReview as halt:
        await src.touch_source_halted(r.session, r.source.source_id)
        return await _finish(r, "halted", halt.reason, halt.proposed)
    for chunk, decision in decided:
        await _absence(r, chunk, decision)
    await src.touch_source_crawled(r.session, r.source.source_id, r.req.now)
    if r.retired:
        await ledger.touch_corpus_epoch(r.session, _epoch_scope(r.source), r.source.tenant_id)
    return await _finish(r, "noop")


async def _drifted(r: _Run, delta: Delta, live_count: int) -> bool:
    """A release applies EXACTLY what the reviewer saw: same counts, same parser, normaliser and
    reader version (ADR 0052)."""
    assert r.req.release_of is not None
    seen = await release_repo.fetch_halted_baseline(r.session, r.req.release_of)
    if seen is None:
        return True
    now = delta.counts() | {"live": live_count}
    if any(seen.proposed.get(k) != now.get(k) for k in COUNT_KEYS):
        return True
    return (seen.parser_version, seen.normaliser_version, seen.reader_version) != (
        r.versions.parser,
        r.versions.normaliser,
        r.req.reader_version,
    )


async def _refuse_duplicate_bytes(r: _Run) -> None:
    """One document, one source (0029): name the source already holding these bytes."""
    other = await docs.fetch_live_copy_elsewhere(
        r.session, r.source.tenant_id, r.req.raw_hash, r.source.source_id
    )
    if other is not None:
        raise DuplicateBytesError(other)


async def _rows_guard(r: _Run, latest: DocumentRow | None) -> None:
    """A document that had appetite rows and reads none halts (ADR 0048). A release does not lift it:
    it lifts the 30% fraction only (invariant 3), and this is the reader breaking, not a volume."""
    if latest is None:
        return
    prev = latest.row_count  # None: written before the count existed; then ask the data
    if prev is None:
        prev = await appetite_repo.fetch_live_row_count(r.session, r.req.source_id)
    check_rows_halt(prev, r.req.row_count, r.settings.rows_fell_ratio)


async def _changed(r: _Run, live: list[LiveChunk], latest: DocumentRow | None) -> IngestResult:
    s = r.settings
    cfg = DeltaConfig(s.halt_fraction, s.halt_min_live_chunks, r.req.release_of is not None)
    try:
        delta = compute_delta(live, r.req.chunks, cfg)
        await _rows_guard(r, latest)
    except HaltForReview as halt:
        await src.touch_source_halted(r.session, r.source.source_id)
        return await _finish(r, "halted", halt.reason, halt.proposed)
    await _refuse_duplicate_bytes(r)
    if r.req.release_of is not None and await _drifted(r, delta, len(live)):
        return await _finish(r, "halted", "release_drift", delta.counts() | {"live": len(live)})
    await docs.insert_document(
        r.session,
        NewDocument(
            r.document_id,
            r.source.tenant_id,
            r.source.source_id,
            r.req.raw_hash,
            r.req.content_hash,
            1 if latest is None else latest.revision + 1,
            r.req.now,
            r.req.can_express_decline,
            r.req.shapes,
            r.req.row_count,
        ),
    )
    if latest is not None:
        await docs.touch_supersede_document(r.session, latest.document_id, r.document_id)
    await write_legend_entries(r.session, r.source, r.document_id, r.req.legend_entries)
    await _write(r, delta)
    await src.touch_source_changed(
        r.session, r.source.source_id, r.req.now, r.req.etag, r.req.last_modified
    )
    return await _finish(r, "ok")


async def _write(r: _Run, delta: Delta) -> None:
    """The chunks of an applied diff: seen, absent, moved, new, replaced; then the epoch and the
    vectors. Absences first, so a chunk retired here frees its slot; moves before any insert, so a
    new chunk never lands on a slot a moved chunk still holds (ADR 0049)."""
    seen = [old.chunk_id for old, _ in delta.to_touch]
    if seen:
        await ledger.touch_seen(r.session, seen, r.document_id, r.req.now)
        r.touched = len(seen)
    for gone in delta.absent:
        await _absence(r, gone)
    moves = [(old.chunk_id, new.slot_key) for old, new in delta.moved]
    await ledger.touch_move_slots(r.session, r.source.source_id, moves)
    r.quarantined = await ledger.fetch_quarantined_hashes(r.session, r.source.source_id)
    for fresh in delta.to_embed:
        await _insert(r, fresh, uuid7(), 1)
    for old, new in delta.replaced:
        await _replace(r, old, new)
    hashes = [c.chunk_hash for c in r.req.chunks]
    r.leftovers = await ledger.touch_retire_quarantined_leftovers(
        r.session, r.source.source_id, hashes, r.req.now
    ) + await ledger.touch_retire_quarantined_orphans(
        r.session, r.source.source_id, hashes, [c.slot_key for c in r.req.chunks], r.req.now
    )  # both counted as leftovers_superseded: an orphan is superseded by nothing (ADR 0044)
    if r.inserted or r.retired:
        epoch = await ledger.touch_corpus_epoch(
            r.session, _epoch_scope(r.source), r.source.tenant_id
        )
        if (
            r.live_new and r.req.embedding is not None
        ):  # every live chunk written here is searchable
            await vectors.insert_vectors(r.session, r.live_new, r.req.embedding, epoch)


async def _rebaseline(r: _Run, live: list[LiveChunk], latest: DocumentRow) -> IngestResult:
    """Exempt from the 30% halt and from nothing else (invariant 3): the vanish halt stays, a
    replacement supersedes as in any run, an absence is only recorded. Same bytes, same document: only
    what the new reading computes is updated; the source's crawl state is not touched. A person's
    release of a vanish halt lifts that halt for exactly what they saw (ADR 0040 addendum)."""
    s = r.settings
    released = r.req.release_of is not None
    cfg = DeltaConfig(s.halt_fraction, s.halt_min_live_chunks, True, vanish_released=released)
    try:
        delta = compute_delta(live, r.req.chunks, cfg)
        await _rows_guard(r, latest)
    except HaltForReview as halt:
        await src.touch_source_halted(r.session, r.source.source_id)
        return await _finish(r, "halted", halt.reason, halt.proposed)
    if released and await _drifted(r, delta, len(live)):
        return await _finish(r, "halted", "release_drift", delta.counts() | {"live": len(live)})
    r.document_id = latest.document_id
    await docs.touch_document_read(
        r.session, latest.document_id, r.req.can_express_decline, r.req.shapes, r.req.row_count
    )
    await write_legend_entries(r.session, r.source, r.document_id, r.req.legend_entries)
    await _write(r, delta)
    return await _finish(r, "ok")


async def _crawl(r: _Run, latest: DocumentRow | None) -> IngestResult:
    """A crawl or an upload: unchanged bytes confirm what is live; changed bytes are diffed."""
    live = await ledger.fetch_live_chunks(r.session, r.req.source_id)
    unchanged = latest is not None and (
        r.req.raw_hash == latest.raw_hash or r.req.content_hash == latest.content_hash
    )
    if r.req.not_modified or unchanged:
        return await _unchanged(r, live)
    return await _changed(r, live, latest)


async def _start_rebaseline(r: _Run, latest: DocumentRow | None) -> IngestResult:
    last = await run_repo.fetch_last_write(r.session, r.source.source_id)
    refusal = rebaseline_refusal(
        r.req,
        r.source,
        latest,
        last.versions if last else None,
        last.reader_version if last else None,
    )
    if refusal is not None or latest is None:
        raise RebaselineRefused(refusal or "rebaseline_no_document")
    return await _rebaseline(
        r, await ledger.fetch_live_chunks(r.session, r.source.source_id), latest
    )


async def ingest(session: AsyncSession, req: IngestRequest, settings: Settings) -> IngestResult:
    """Apply one prepared crawl or upload. The caller owns the transaction and commits it."""
    if not await src.fetch_try_source_lock(session, req.source_id):
        raise SourceBusyError(str(req.source_id))
    source = await src.fetch_source(session, req.source_id)
    if source is None:
        raise LookupError(f"unknown source {req.source_id}")
    r = _Run(session, req, source, settings)
    if req.release_of is not None and not await release_repo.fetch_is_approved_release(
        session, req.run_id, req.release_of
    ):
        raise LookupError(f"run {req.run_id} is not an approved release of {req.release_of}")
    latest = await docs.fetch_latest_document(session, req.source_id)
    if req.rebaseline:
        result = await _start_rebaseline(r, latest)
    elif source.status == "halted" and req.release_of is None:  # waiting for a human
        return await _finish(r, "halted", "source is halted pending review")
    else:
        result = await _crawl(r, latest)
    if req.release_of is not None and result.outcome in ("ok", "noop"):
        await release_repo.touch_source_active(session, req.source_id)  # the reviewed halt is over
    return result
