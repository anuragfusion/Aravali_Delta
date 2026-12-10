"""Start a GLOBAL ingestion run from an uploaded PDF (service role only, enforced in api/).

The PDF is untrusted bytes: only its size, magic and page count are looked at here; parsing for
content stays in the worker. Nothing is stored until every check has passed."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from hashlib import sha256
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

import core.ingest as ingest_mod
from core.config.settings import Settings
from core.db import AsyncEngine, plain_session
from core.db.repositories import runs
from core.db.repositories.re_enrich import fetch_sources_due_retry
from core.db.repositories.reference import fetch_carrier_name
from core.db.repositories.sources import fetch_source, fetch_try_source_lock, upsert_source
from core.models.context import GLOBAL
from core.models.ids import uuid7
from core.models.runs import GlobalRunRequest, Queue, StartedRun, TriggerError
from core.parsing.html import is_html
from core.storage.ports import ObjectStore

log = structlog.get_logger()
Enqueue = Callable[[UUID, Queue], Awaitable[None]]
_MAGIC = b"%PDF-"


async def _check_pdf(data: bytes, settings: Settings, html: bool = False) -> None:
    if len(data) > settings.max_pdf_bytes:
        raise TriggerError("too_large", "the PDF is over the size limit")
    if html and settings.html_enabled and is_html(data):
        pass  # one synthetic page; the parser, not this check, decides what it holds
    elif not data.startswith(_MAGIC):
        raise TriggerError("not_pdf", "the bytes are not a PDF")
    try:  # a PDF the reader cannot open is left to the worker to quarantine
        read = await asyncio.to_thread(ingest_mod.read_pdf, data)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - untrusted bytes: any parser failure is the worker's to record
        return
    doc = read[0] if isinstance(read, tuple) else read
    if len(doc.pages) > settings.max_pdf_pages:
        raise TriggerError("too_many_pages", "the PDF is over the page limit")


async def _resolve_source(session: AsyncSession, req: GlobalRunRequest) -> UUID:
    if req.source_id is not None:
        row = await fetch_source(session, req.source_id)
        if row is None or row.tenant_id != GLOBAL:
            raise TriggerError("source_not_found", "no such source")
        return req.source_id
    assert req.url is not None and req.carrier_id is not None  # the schema guarantees one form
    if await fetch_carrier_name(session, req.carrier_id) is None:
        raise TriggerError("carrier_not_found", "no such carrier")
    sid, created = await upsert_source(session, GLOBAL, req.url, "carrier_site", req.carrier_id)
    if not created:  # a URL belongs to one carrier: another carrier naming it is a mistake
        row = await fetch_source(session, sid)
        if row is None or row.carrier_id != req.carrier_id:
            raise TriggerError("carrier_mismatch", "the URL is registered to another carrier")
    return sid


async def start_global_run(
    engine: AsyncEngine,
    store: ObjectStore,
    enqueue: Enqueue,
    settings: Settings,
    req: GlobalRunRequest,
) -> StartedRun:
    await _check_pdf(req.pdf, settings, req.html)
    run_id = uuid7()
    async with plain_session(engine) as session:
        source_id = await _resolve_source(session, req)
        if not await fetch_try_source_lock(session, source_id) or await runs.fetch_open_run(
            session, source_id
        ):
            raise TriggerError("source_busy", "source_busy: a run is already open on this source")
        key = _corpus_key(source_id, req.pdf)
        await store.put(GLOBAL, key, req.pdf)
        await runs.insert_run(
            session,
            run_id=run_id,
            tenant_id=GLOBAL,
            queue=Queue.GLOBAL,
            trace_id=uuid7(),
            source_object_key=key,
            source_id=source_id,
        )
    try:
        await enqueue(run_id, Queue.GLOBAL)
    except Exception as exc:
        async with plain_session(engine) as session:
            await runs.touch_run_error(session, run_id, "enqueue_failed")
        log.error("ingest_trigger.enqueue_failed", run_id=str(run_id), source_id=str(source_id))
        raise TriggerError("enqueue_failed", "the queue is unavailable") from exc
    return StartedRun(run_id, source_id)


def _corpus_key(source_id: UUID, pdf: bytes) -> str:
    return f"corpus/{source_id}/{sha256(pdf).hexdigest()}.pdf"


async def store_global_pdf(
    store: ObjectStore, settings: Settings, source_id: UUID, pdf: bytes, html: bool = False
) -> str:
    """Bytes only (the fetcher's `--no-ingest`): the same checks and the same content-addressed key as
    `start_global_run`, no run, nothing queued. A PDF the checks refuse is never stored."""
    await _check_pdf(pdf, settings, html)
    key = _corpus_key(source_id, pdf)
    await store.put(GLOBAL, key, pdf)
    return key


async def start_run_from_key(
    engine: AsyncEngine, enqueue: Enqueue, source_id: UUID, key: str
) -> StartedRun:
    """A run on bytes already in the store: the same lock and open-run guard as `start_global_run`,
    and the bytes are never fetched again."""
    run_id = uuid7()
    async with plain_session(engine) as session:
        if not await fetch_try_source_lock(session, source_id) or await runs.fetch_open_run(
            session, source_id
        ):
            raise TriggerError("source_busy", "source_busy: a run is already open on this source")
        await runs.insert_run(
            session, run_id=run_id, tenant_id=GLOBAL, queue=Queue.GLOBAL, trace_id=uuid7(),
            source_object_key=key, source_id=source_id,
        )  # fmt: skip
    await _enqueue(engine, enqueue, run_id, Queue.GLOBAL)
    return StartedRun(run_id, source_id)


async def _operator_run(session: AsyncSession, source_id: UUID, mode: str) -> tuple[UUID, Queue]:
    """The guards every re-derivation shares (ADR 0044): a named source, not halted, not disabled,
    with a written document to re-read, and no other run open on it."""
    row = await fetch_source(session, source_id)
    if row is None:
        raise TriggerError("source_not_found", "no such source")
    if row.status in ("halted", "disabled"):
        raise TriggerError(f"{mode}_source_{row.status}", f"the source is {row.status}")
    last = await runs.fetch_last_write(session, source_id)
    if last is None:
        raise TriggerError(f"{mode}_no_document", "the source has no document to re-read")
    if not await fetch_try_source_lock(session, source_id) or await runs.fetch_open_run(
        session, source_id
    ):
        raise TriggerError("source_busy", "source_busy: a run is already open on this source")
    run_id, queue = uuid7(), Queue.GLOBAL if row.tenant_id == GLOBAL else Queue.TENANT
    await runs.insert_run(
        session, run_id=run_id, tenant_id=row.tenant_id, queue=queue, trace_id=uuid7(),
        source_object_key=last.object_key, source_id=source_id, mode=mode,
    )  # fmt: skip
    return run_id, queue


async def start_re_enrich(
    engine: AsyncEngine, enqueue: Enqueue, source_id: UUID, mode: str
) -> StartedRun:
    """Re-enrich (an operator's act on live chunks) or enrich-retry (the schedule's, on failed ones):
    the stored bytes, the same parser, the enrichment deployed now (ADR 0044). Never on deploy."""
    if mode not in ("re_enrich", "enrich_retry"):
        raise ValueError(f"not a re-enrich mode: {mode!r}")
    async with plain_session(engine) as session:
        run_id, queue = await _operator_run(session, source_id, mode)
    await _enqueue(engine, enqueue, run_id, queue)
    return StartedRun(run_id, source_id)


async def _enqueue(engine: AsyncEngine, enqueue: Enqueue, run_id: UUID, queue: Queue) -> None:
    try:
        await enqueue(run_id, queue)
    except Exception as exc:
        async with plain_session(engine) as session:
            await runs.touch_run_error(session, run_id, "enqueue_failed")
        log.error("operator_run.enqueue_failed", run_id=str(run_id))
        raise TriggerError("enqueue_failed", "the queue is unavailable") from exc


async def start_rebaseline(engine: AsyncEngine, enqueue: Enqueue, source_id: UUID) -> StartedRun:
    """An operator's explicit re-read of the bytes ALREADY stored for a source, under the versions
    deployed now (ADR 0040). Never the default, never run on deploy. The worker refuses it if the bytes
    or the versions turn out not to qualify."""
    async with plain_session(engine) as session:
        run_id, queue = await _operator_run(session, source_id, "rebaseline")
    await _enqueue(engine, enqueue, run_id, queue)
    return StartedRun(run_id, source_id)


async def start_due_retries(
    engine: AsyncEngine, enqueue: Enqueue, settings: Settings, now: datetime
) -> list[UUID]:
    """The schedule's tick (ADR 0044): one enrich-retry run per source with a failed chunk now due, at
    most `enrich_retry_max_sources`. A source that cannot take one (busy, halted, disabled) is skipped
    and comes up at the next tick. It touches only chunks already quarantined, so it needs no operator."""
    async with plain_session(engine) as session:
        due = await fetch_sources_due_retry(
            session, now, settings.enrich_retry_base_seconds, settings.enrich_retry_max_sources
        )
    started: list[UUID] = []
    for source_id in due:
        try:
            started.append(
                (await start_re_enrich(engine, enqueue, source_id, "enrich_retry")).run_id
            )
        except TriggerError as skipped:
            log.info("enrich_retry.skipped", source_id=str(source_id), code=skipped.code)
    return started
