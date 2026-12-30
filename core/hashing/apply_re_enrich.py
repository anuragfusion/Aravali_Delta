"""Re-enrich and enrich-retry applied in ONE transaction (ADR 0044). No model is called here.

Re-enrich touches LIVE chunks, so it is an operator's act and keeps the 30% halt: a changed enrichment
supersedes its chunk (same hash, same slot, next revision, the vector carried), an unchanged one is only
marked current, and a failed one is left exactly as it was. Enrich-retry touches only chunks already
quarantined because enrichment failed: it retires nothing live except a stale predecessor its own
crawl had meant to replace, so it is never halted, and a chunk that fails again waits longer.
"""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import Settings
from core.db.repositories import appetite as appetite_repo
from core.db.repositories import documents as docs
from core.db.repositories import ledger, vectors
from core.db.repositories import re_enrich as repo
from core.db.repositories import release as release_repo
from core.db.repositories import runs as run_repo
from core.db.repositories import sources as src
from core.hashing.apply import SourceBusyError, write_legend_entries
from core.hashing.delta import check_halt
from core.hashing.re_enrich import Matched, match, refusal, retry_delay
from core.hashing.rows_fell import check_rows_halt
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.ingest import (
    Delta,
    DeltaConfig,
    HaltForReview,
    IncomingChunk,
    IngestResult,
    LiveChunk,
    NewChunk,
    ReEnrichRefused,
    ReEnrichRequest,
    RunResult,
    SourceRow,
    initial_state,
)
from core.models.release import COUNT_KEYS


@dataclass
class _Run:
    session: AsyncSession
    req: ReEnrichRequest
    source: SourceRow
    settings: Settings
    document_id: UUID
    inserted: int = 0
    retired: int = 0
    touched: int = 0
    epoch: int | None = None


def _epoch_scope(source: SourceRow) -> str:
    return source.tenant_id if source.tenant_id != GLOBAL else f"GLOBAL:{source.carrier_id or '*'}"


async def _epoch(r: _Run) -> int:
    if r.epoch is None:
        r.epoch = await ledger.touch_corpus_epoch(
            r.session, _epoch_scope(r.source), r.source.tenant_id
        )
    return r.epoch


async def _finish(
    r: _Run, outcome: str, reason: str | None = None, proposed: dict[str, int] | None = None
) -> IngestResult:
    await run_repo.touch_run_result(
        r.session,
        RunResult(r.req.run_id, r.source.source_id, outcome, r.req.versions, reason, proposed,
                  r.req.enrichment_version, (r.inserted, r.retired, 0), r.req.reader_version,
                  r.req.reader_counts),
    )  # fmt: skip
    return IngestResult(outcome, r.inserted, r.retired, r.touched, reason)


async def _insert(
    r: _Run, chunk: IncomingChunk, lineage: UUID, revision: int, has_vector: bool
) -> UUID:
    state, reason = initial_state(chunk, has_vector)
    new = NewChunk(
        r.source.tenant_id, r.source.source_id, r.document_id, uuid7(), lineage, revision, chunk,
        state, reason, r.req.versions, r.req.now, r.req.enrichment_version,
    )  # fmt: skip
    await ledger.insert_chunk(r.session, new)
    await ledger.touch_retire_failed_attempts(r.session, new)
    if chunk.appetite and r.source.carrier_id is not None:
        await appetite_repo.insert_appetite_rows(r.session, new, r.source.carrier_id)
    r.inserted += 1
    return new.chunk_id


async def _retire_live(r: _Run, old: LiveChunk) -> None:
    await vectors.delete_vectors(r.session, [old.chunk_id])  # the index never outlives `live`
    await ledger.touch_retire(r.session, old.chunk_id, r.req.now)  # frees the live slot first
    r.retired += 1


async def _supersede(r: _Run, old: LiveChunk, new: IncomingChunk) -> None:
    """Same hash, same slot: the next revision, with its vectors carried (every embedding generation,
    ADR 0073), never re-embedded."""
    carried = await vectors.fetch_vector_copies(r.session, old.chunk_id)
    if not carried:
        raise LookupError(f"live chunk {old.chunk_id} has no vector")
    await _retire_live(r, old)
    new_id = await _insert(r, new, old.lineage_id, old.revision + 1, True)
    await ledger.touch_link_successor(r.session, old.chunk_id, new_id)
    epoch = await _epoch(r)
    for vec, model in carried:
        await vectors.insert_vector_copy(
            r.session, new_id, vec, model, r.req.lexical[new.chunk_hash], epoch
        )


async def _split(r: _Run, m: Matched) -> tuple[list[UUID], list[tuple[LiveChunk, IncomingChunk]]]:
    """Unchanged (only marked current) and changed (superseded). A chunk whose new enrichment cannot
    be live is in neither: it is left exactly as it was (invariants 3 and 6)."""
    old = await repo.fetch_enrichment_forms(r.session, [c.chunk_id for c, _ in m.live])
    has_carrier = r.source.carrier_id is not None
    same: list[UUID] = []
    changed: list[tuple[LiveChunk, IncomingChunk]] = []
    for held, i in m.live:
        new = r.req.chunks[i]
        if initial_state(new, True)[0] != "live":
            continue
        if old.get(held.chunk_id) == repo.enrichment_form(new, has_carrier):
            same.append(held.chunk_id)
        else:
            changed.append((held, new))
    return same, changed


async def _drifted(r: _Run, proposed: dict[str, int]) -> bool:
    """A release applies EXACTLY what the reviewer saw: counts, versions, the enrichment version and
    the reader version (ADR 0052)."""
    assert r.req.release_of is not None
    seen = await release_repo.fetch_halted_baseline(r.session, r.req.release_of)
    if seen is None or any(seen.proposed.get(k) != proposed.get(k) for k in COUNT_KEYS):
        return True
    v = r.req.versions
    seen_as = (seen.parser_version, seen.normaliser_version, seen.enrichment_version)
    return (*seen_as, seen.reader_version) != (
        v.parser, v.normaliser, r.req.enrichment_version, r.req.reader_version,
    )  # fmt: skip


async def _rows_guard(r: _Run, changed: list[tuple[LiveChunk, IncomingChunk]]) -> dict[str, int]:
    """A re-enrich that leaves a source with rows and none HALTS (ADR 0048), a release does not lift
    it: this is the reader breaking, not a volume. A quarantined replacement retires nothing."""
    live = [(o, n) for o, n in changed if not n.is_quarantined]
    before = await appetite_repo.fetch_live_row_count(r.session, r.source.source_id)
    lost = await appetite_repo.fetch_chunk_row_count(r.session, [o.chunk_id for o, _ in live])
    after = before - lost + sum(len(n.appetite) for _, n in live)
    check_rows_halt(before, after, r.settings.rows_fell_ratio)
    return {"rows_before": before, "rows_after": after}  # the ops view flags a fall (rows_dropped)


async def _re_enrich(r: _Run, m: Matched, live_count: int) -> IngestResult:
    same, changed = await _split(r, m)
    delta = Delta(
        (), (), tuple(changed), ()
    )  # the halt counts replacements; `same` retires nothing
    proposed = delta.counts() | {"to_touch": len(same), "live": live_count}
    s = r.settings
    try:
        check_halt(delta, live_count, DeltaConfig(s.halt_fraction, s.halt_min_live_chunks,
                                                  r.req.release_of is not None))  # fmt: skip
        rows = await _rows_guard(r, changed)
    except HaltForReview as halt:
        await src.touch_source_halted(r.session, r.source.source_id)
        return await _finish(r, "halted", halt.reason, proposed)
    if r.req.release_of is not None and await _drifted(r, proposed):
        return await _finish(r, "halted", "release_drift", proposed)
    await repo.touch_enrichment_version(r.session, same, r.req.enrichment_version)
    await write_legend_entries(r.session, r.source, r.document_id, r.req.legend_entries)
    r.touched = len(same)
    for old, new in changed:
        await _supersede(r, old, new)
    if r.req.release_of is not None:
        await release_repo.touch_source_active(r.session, r.source.source_id)
    return await _finish(r, "ok", proposed=rows)


async def _failed_again(r: _Run, chunk_id: UUID, attempts: int) -> None:
    s = r.settings
    wait = retry_delay(attempts, timedelta(seconds=s.enrich_retry_base_seconds),
                       s.enrich_retry_max_attempts)  # fmt: skip
    nxt, given_up = (None, r.req.now) if wait is None else (r.req.now + wait, None)
    await repo.touch_enrich_attempt(r.session, chunk_id, attempts, nxt, given_up)


async def _retry_one(r: _Run, failed: LiveChunk, new: IncomingChunk, m: Matched) -> None:
    has_vector = new.chunk_hash in r.req.vectors
    state, _ = initial_state(new, has_vector)
    pred = m.displaced.get(new.slot_key) if state == "live" else None
    if pred is not None:  # the replacement its crawl meant to make, now that it can be live
        await _retire_live(r, pred)
    base = pred or failed
    revision = max(failed.revision, base.revision) + 1
    new_id = await _insert(r, new, base.lineage_id, revision, has_vector)
    if pred is not None:
        await ledger.touch_link_successor(r.session, pred.chunk_id, new_id)
    if state == "live" and r.req.embedding is not None:
        epoch = await _epoch(r)
        await vectors.insert_vectors(
            r.session, [(new_id, r.req.vectors[new.chunk_hash])], r.req.embedding, epoch
        )


async def _retry(r: _Run, m: Matched) -> IngestResult:
    s = r.settings
    due = await repo.fetch_due_retries(r.session, r.source.source_id, r.req.now,
                                       s.enrich_retry_base_seconds, s.enrich_retry_max_chunks)  # fmt: skip
    for failed, i in m.retry:
        if failed.chunk_id not in due:
            continue
        new = r.req.chunks[i]
        if new.is_quarantined and (new.quarantine_reason or "").startswith("enrichment_"):
            await _failed_again(r, failed.chunk_id, due[failed.chunk_id] + 1)
        else:
            await _retry_one(r, failed, new, m)
    return await _finish(r, "ok")


async def _matched(r: _Run) -> tuple[Matched, int]:
    sid = r.source.source_id
    live = await ledger.fetch_live_chunks(r.session, sid)
    failed = await ledger.fetch_failed_enrichments(r.session, sid)
    stuck = frozenset(await ledger.fetch_quarantined_hashes(r.session, sid))
    m = match(live, failed, stuck, r.req.chunks, r.req.versions)
    if m is None:
        raise ReEnrichRefused(f"{r.req.mode}_content_differs")
    return m, len(live)


async def _refuse(session: AsyncSession, req: ReEnrichRequest, source: SourceRow) -> UUID:
    if req.release_of is not None and not await release_repo.fetch_is_approved_release(
        session, req.run_id, req.release_of
    ):
        raise LookupError(f"run {req.run_id} is not an approved release of {req.release_of}")
    latest = await docs.fetch_latest_document(session, req.source_id)
    last = await run_repo.fetch_last_write(session, req.source_id)
    status = "active" if req.release_of is not None else source.status  # the reviewed halt
    code = refusal(
        mode=req.mode, status=status, latest_raw=latest.raw_hash if latest else None,
        raw=req.raw_hash, last=last.versions if last else None, now=req.versions,
    )  # fmt: skip
    if code is not None or latest is None:
        raise ReEnrichRefused(code or f"{req.mode}_no_document")
    return latest.document_id


async def apply_re_enrich(
    session: AsyncSession, req: ReEnrichRequest, settings: Settings
) -> IngestResult:
    """The caller owns the transaction. A refusal raises ReEnrichRefused and writes nothing."""
    if not await src.fetch_try_source_lock(session, req.source_id):
        raise SourceBusyError(str(req.source_id))
    source = await src.fetch_source(session, req.source_id)
    if source is None:
        raise LookupError(f"unknown source {req.source_id}")
    r = _Run(session, req, source, settings, await _refuse(session, req, source))
    m, live_count = await _matched(r)
    if req.mode == "enrich_retry":
        return await _retry(r, m)
    return await _re_enrich(r, m, live_count)
