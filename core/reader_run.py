"""The page reader's step in an ingest or a re-enrich run (ADR 0052). A module, not a package.

Order, after the pattern path has drafted its rows:

  1. the gate (no IO): setting on, GLOBAL, not one appetite draft in the document; else nothing;
  2. a short read session: the stored reply halves for (these bytes, this reader_version), and the
     codes a human confirmed for this document (only when the source's latest document IS these bytes);
  3. no session open: the model reads only the missing halves;
  4. its own short transaction: the new halves are stored BEFORE the apply transaction opens, so a run
     that later halts still keeps them and its release re-derives with no model call (ADR 0051).
"""

from typing import Any

import structlog

from core.config.tasks import Task
from core.db.repositories import documents as docs
from core.db.repositories.legend import fetch_confirmed_lob_codes
from core.db.repositories.reader_replies import fetch_reader_replies, insert_reader_replies
from core.db.session import queue_session
from core.enrichment.read_document import ReadConfig, version_for
from core.enrichment.reader_ingest import (
    Codes,
    ReaderGiven,
    ReaderResult,
    closed,
    gate_open,
    llm_read_silent,
    renderer,
)
from core.enrichment.sections_rows import Context
from core.hashing.hashes import raw_hash
from core.ingest import IngestDeps, Inputs
from core.models.context import CallScope
from core.models.ingest import IncomingChunk

log = structlog.get_logger()


def read_config(deps: IngestDeps, inputs: Inputs) -> ReadConfig:
    """Levels unknown (the table stays empty) and no line named by the run (owner ruling)."""
    s = deps.settings
    return ReadConfig(
        CallScope(inputs.run.tenant_id, str(inputs.run.trace_id)),
        s.task_models[Task.EXTRACT].alias, Context(inputs.carrier_name, ()),
        row_tol=s.status_row_tol_points, concurrency=s.reader_concurrency,
        sections_version=s.reader_sections_prompt, wrap=s.label_wrap,
    )  # fmt: skip


async def _given(deps: IngestDeps, inputs: Inputs, raw: str, version: str) -> tuple[Any, Codes]:
    async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as s:
        stored = await fetch_reader_replies(s, raw, version)
        latest = await docs.fetch_latest_document(s, inputs.source.source_id)
        same = latest is not None and latest.raw_hash == raw  # never another document's codes
        codes = await fetch_confirmed_lob_codes(s, latest.document_id) if same and latest else {}
    return stored, codes


async def run_reader(
    deps: IngestDeps, inputs: Inputs, data: bytes, doc: Any, chunks: list[IncomingChunk]
) -> ReaderResult:
    """The chunks unchanged and nothing read when the gate is closed."""
    if not gate_open(inputs.run.tenant_id, deps.settings.reader_ingest_enabled, chunks):
        return closed(chunks)
    cfg = read_config(deps, inputs)
    raw, version = raw_hash(data), version_for(cfg)
    stored, codes = await _given(deps, inputs, raw, version)
    given = ReaderGiven(stored, codes, renderer(data, deps.settings))
    out = await llm_read_silent(deps.gateway, doc, chunks, cfg, given)
    if out.new_halves:
        async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as s:
            await insert_reader_replies(s, raw, version, out.new_halves)
    log.info("ingest.stage", stage="reader", state="done", stored=len(stored),
             new=len(out.new_halves), **dict(out.counts or {}))  # fmt: skip
    return out
