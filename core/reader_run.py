"""The page reader's step in an ingest or a re-enrich run (ADR 0052). A module, not a package.

Order (the pattern path is gone, ADR 0056):

  1. the gate (no IO): setting on, GLOBAL, not one appetite draft in the document; else nothing;
  2. a short read session: the stored reply halves for (these bytes, this reader_version), and the
     codes and levels a human confirmed for this document (only when the source's latest document IS
     these bytes; ADR 0054: the level table is this document's confirmed entries, nothing else);
  3. no session open: the model reads only the missing halves;
  4. its own short transaction: the new halves are stored BEFORE the apply transaction opens, so a run
     that later halts still keeps them and its release re-derives with no model call (ADR 0051).
"""

from dataclasses import replace
from typing import Any

import structlog

from core.config.settings import Settings
from core.config.tasks import Task
from core.db.repositories import documents as docs
from core.db.repositories.legend import fetch_confirmed_lob_codes, fetch_legend_entries
from core.db.repositories.reader_replies import fetch_reader_halves, insert_reader_halves
from core.db.session import queue_session
from core.enrichment.confirmed_levels import level_table
from core.enrichment.decline import can_express_decline, reader_entries
from core.enrichment.grid_rows import CellConfig
from core.enrichment.levels import LevelTable
from core.enrichment.read_document import ReadConfig, versions_for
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


def read_config_for(s: Settings, tenant_id: str, trace_id: object) -> ReadConfig:
    """No line named by the run (owner ruling); the level table is added once it is read. The grid
    step is on (ADR 0055 B6). One place, so a backfill reads under the version a run does."""
    return ReadConfig(
        CallScope(tenant_id, str(trace_id)),
        s.task_models[Task.EXTRACT].alias, Context(()),
        row_tol=s.status_row_tol_points, concurrency=s.reader_concurrency,
        sections_version=s.reader_sections_prompt, wrap=s.label_wrap,
        cells=CellConfig(s.swatch_ink_band, s.swatch_ink_near_edge, s.label_wrap, s.mark_ink_step),
        model_tag=s.reader_model_tag, attempts=s.reader_read_attempts,
        tables=s.reader_tables_enabled,  # ADR 0058: not in version_for; its own key
    )  # fmt: skip


def read_config(deps: IngestDeps, inputs: Inputs) -> ReadConfig:
    run = inputs.run
    return read_config_for(deps.settings, run.tenant_id, run.trace_id)


Table = LevelTable


async def _given(
    deps: IngestDeps, inputs: Inputs, raw: str, versions: dict[str, str]
) -> tuple[Any, Codes, Table]:
    async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as s:
        stored = await fetch_reader_halves(s, raw, versions)  # each half under its own key
        latest = await docs.fetch_latest_document(s, inputs.source.source_id)
        if latest is None or latest.raw_hash != raw:  # never another document's codes or levels
            return stored, {}, {}
        codes = await fetch_confirmed_lob_codes(s, latest.document_id)
        entries = await fetch_legend_entries(s, latest.document_id)
    return stored, codes, level_table(entries, deps.settings.confirmed_level_confidence)


async def run_reader(
    deps: IngestDeps, inputs: Inputs, data: bytes, doc: Any, chunks: list[IncomingChunk]
) -> ReaderResult:
    """The chunks unchanged and nothing read when the gate is closed."""
    if not gate_open(inputs.run.tenant_id, deps.settings.reader_ingest_enabled, chunks):
        return closed(chunks)
    cfg = read_config(deps, inputs)
    raw, versions = raw_hash(data), versions_for(cfg)
    stored, codes, table = await _given(deps, inputs, raw, versions)
    cfg = replace(cfg, table=table)  # not in the version: a confirmation never re-reads a page
    given = ReaderGiven(stored, codes, renderer(data, deps.settings))
    out = await llm_read_silent(deps.gateway, doc, chunks, cfg, given)
    if out.new_halves:
        async with queue_session(deps.engine, deps.queue, inputs.run.tenant_id) as s:
            await insert_reader_halves(s, raw, versions, out.new_halves)
    log.info("ingest.stage", stage="reader", state="done", stored=len(stored),
             new=len(out.new_halves), **dict(out.counts or {}))  # fmt: skip
    return replace(out, can_express_decline=can_express_decline(reader_entries(out.legend, table)))
