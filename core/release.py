"""A person decides a halted run (invariant 3, ADR 0034). Mechanism C.

Approve re-derives the diff from the SAME stored bytes against the ledger as it is now. If the counts
or the parser/normaliser versions differ from what the reviewer saw, nothing is stored (409). Otherwise
ONE transaction decides the run (compare-and-set), inserts a release run and writes the audit row; the
release run is queued only after that commit. The release run skips only the 30% halt (core/hashing).
Reject stores no chunk: it closes the run and returns the source to `active`.
"""

from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

from core.config.settings import Settings
from core.db import AsyncEngine, plain_session
from core.db.repositories import release as repo
from core.enrichment import version as enrichment_version
from core.ingest import IngestRefused
from core.models.release import HaltedRun, ReleaseError, seen_keys
from core.models.runs import Queue
from core.rederive import BytesGone, rederive_diff
from core.storage.ports import ObjectStore

Enqueue = Callable[[UUID, Queue], Awaitable[None]]


async def _decidable(engine: AsyncEngine, run_id: UUID) -> HaltedRun:
    async with plain_session(engine) as s:
        run = await repo.fetch_halted_run(s, run_id)
    if run is None:
        raise ReleaseError("not_found", "no such run")
    if not run.is_decidable or run.source_id is None:
        raise ReleaseError("not_decidable", "this run is not a halted run awaiting review")
    return run


def _check_enrichment(run: HaltedRun) -> None:
    """A re-enrich changes no hash, so there is no hash diff to re-derive (ADR 0044). What can move
    under the reviewer is the enrichment code: the one they saw must be the one deployed. The release
    run itself re-checks the counts, the parser and this version before it writes anything."""
    if run.enrichment_version != enrichment_version.ENRICHMENT_VERSION:
        raise ReleaseError("drift", "the enrichment changed since the halt")


async def _check_unchanged(
    engine: AsyncEngine, store: ObjectStore, settings: Settings, run: HaltedRun
) -> None:
    if run.mode == "re_enrich":
        return _check_enrichment(run)
    try:
        now = await rederive_diff(engine, store, settings, run.run_id)
    except BytesGone as gone:
        raise ReleaseError("bytes_gone", "the stored document is gone") from gone
    except IngestRefused as refused:  # the worker would refuse these bytes too
        raise ReleaseError(
            "drift", f"the stored document is now refused: {refused.code}"
        ) from refused
    keys = seen_keys(run.proposed)
    if {k: run.proposed.get(k) for k in keys} != {k: now.counts.get(k) for k in keys}:
        raise ReleaseError("drift", "the proposed change differs from the one that halted")
    if (now.parser_version, now.normaliser_version) != (run.parser_version, run.normaliser_version):
        raise ReleaseError("drift", "the parser or normaliser changed since the halt")


def _detail(run: HaltedRun, note: str, **more: object) -> dict[str, object]:
    return {"run_id": str(run.run_id), "counts": run.proposed, "note": note, **more}


async def _apply(
    engine: AsyncEngine, run: HaltedRun, decision: str, actor: str, note: str
) -> UUID | None:
    """One transaction. A lost compare-and-set (or a second release run) rolls everything back."""
    assert run.source_id is not None
    verb = "approved" if decision == "approve" else "rejected"
    async with plain_session(engine) as s:
        if not await repo.touch_review(s, run.run_id, actor, verb):
            raise ReleaseError("not_decidable", "this run has already been decided")
        release_id = None
        if decision == "approve":
            release_id = await repo.touch_revive_release(s, run.run_id)
            if release_id is None:
                release_id = await repo.insert_release_run(s, run, uuid4())
        else:
            await repo.touch_source_active(s, run.source_id)
        detail = _detail(run, note, release_run_id=None if release_id is None else str(release_id))
        await repo.insert_audit(s, run.tenant_id, actor, f"ingest.release.{verb}", detail)
    return release_id


async def decide(  # noqa: PLR0913 - the ports and the act, by name
    engine: AsyncEngine,
    store: ObjectStore,
    settings: Settings,
    enqueue: Enqueue,
    *,
    run_id: UUID,
    decision: str,
    actor: str,
    note: str,
) -> UUID | None:
    """Returns the release run id on approve, None on reject. Raises ReleaseError on refusal."""
    run = await _decidable(engine, run_id)
    if decision == "approve":
        await _check_unchanged(engine, store, settings, run)
    release_id = await _apply(engine, run, decision, actor, note)
    if release_id is not None:
        await enqueue(release_id, Queue(run.queue))  # after the commit: the row exists first
    return release_id
