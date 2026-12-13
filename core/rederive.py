"""Re-derive what a halted run would have applied, from the bytes it stored (Phase G2c).

Read-only. The run's stored object is read from the store (never fetched again), parsed and chunked
with the code the ingest job uses, and diffed against the source's live chunks by the same
three-way diff. Nothing is written, no lock is taken and no model is called: the diff depends only
on chunk hashes and slots, which enrichment never changes, so tiers 1 to 3 are not run at all.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import core.ingest as ingest_mod
from core.chunking.version import versions_for
from core.config.settings import Settings
from core.db import AsyncEngine, plain_session
from core.db.repositories import jobs, ledger
from core.db.repositories.sources import fetch_source
from core.hashing.delta import diff_chunks
from core.models.context import CallScope
from core.models.ingest import IncomingChunk
from core.reading import structure_reader
from core.storage.ports import ObjectStore

SAMPLE = 20
PREVIEW = 200


@dataclass(frozen=True)
class ChunkRef:
    stable_path: str
    display_path: str
    text_preview: str  # at most PREVIEW characters: the most chunk text any response may carry
    chunk_id: UUID | None = None  # a chunk already in the ledger is identifiable


@dataclass(frozen=True)
class Rederived:
    counts: dict[str, int]  # exactly the keys of the stored proposed_diff
    parser_version: str
    normaliser_version: str
    retired: tuple[ChunkRef, ...]
    added: tuple[ChunkRef, ...]
    replaced: tuple[tuple[ChunkRef, ChunkRef], ...]


class BytesGone(Exception):  # noqa: N818 - a state of the world, not a fault
    """The stored object has expired or been purged. There is no fresh fetch to fall back on."""


class RunNotFound(LookupError):
    """No such run, or it names no source."""


@dataclass(frozen=True)
class JobDetail:
    row: dict[str, Any]
    diff: Rederived | None


def _new_ref(c: IncomingChunk) -> ChunkRef:
    return ChunkRef(c.stable_path, c.display_path, c.text[:PREVIEW])


async def _stored_bytes(store: ObjectStore, tenant_id: str, key: str) -> bytes:
    """core/ may not import boto3, so a missing S3 key is recognised by its error code."""
    try:
        return await store.get(tenant_id, key)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if isinstance(exc, KeyError) or code in ("NoSuchKey", "404"):
            raise BytesGone(key) from exc
        raise


async def rederive_diff(
    engine: AsyncEngine, store: ObjectStore, settings: Settings, run_id: UUID, sample: int = SAMPLE
) -> Rederived:
    async with plain_session(engine) as s:
        run = await jobs.fetch_run(s, run_id)
        source = (
            None
            if run is None or run["source_id"] is None
            else await fetch_source(s, run["source_id"])
        )
        if run is None or source is None:
            raise RunNotFound(str(run_id))
        live = await ledger.fetch_live_chunks(s, source.source_id)
    data = await _stored_bytes(store, run["tenant_id"], run["source_object_key"])
    authority = ingest_mod.authority_for(source.tenant_id, source.source_type)
    # looked up at call time through the module: the very function the ingest job calls
    cached = structure_reader(settings, engine, None, CallScope(source.tenant_id, str(run_id)))
    doc, _, chunks = await ingest_mod.derive_chunks(settings, data, authority, cached)
    delta = diff_chunks(live, chunks)
    old_ids = [o.chunk_id for o in delta.absent[:sample]] + [
        o.chunk_id for o, _ in delta.replaced[:sample]
    ]
    async with plain_session(engine) as s:
        found = await jobs.fetch_chunk_refs(s, old_ids, PREVIEW)

    def old(chunk_id: UUID) -> ChunkRef:
        path, display, body = found[chunk_id]
        return ChunkRef(path, display, body, chunk_id)

    v = versions_for(doc)
    return Rederived(
        counts=delta.counts() | {"live": len(live)},
        parser_version=v.parser,
        normaliser_version=v.normaliser,
        retired=tuple(old(o.chunk_id) for o in delta.absent[:sample]),
        added=tuple(_new_ref(c) for c in delta.to_embed[:sample]),
        replaced=tuple((old(o.chunk_id), _new_ref(n)) for o, n in delta.replaced[:sample]),
    )


async def job_detail(
    engine: AsyncEngine, store: ObjectStore, settings: Settings, run_id: UUID
) -> JobDetail:
    """A run's row; a halted run also carries its re-derived diff. Any other outcome reads nothing."""
    async with plain_session(engine) as s:
        row = await jobs.fetch_run(s, run_id)
    if row is None:
        raise RunNotFound(str(run_id))
    diff = None
    if row["outcome"] == "halted":
        try:
            diff = await rederive_diff(engine, store, settings, run_id)
        except ingest_mod.IngestRefused:  # the worker would refuse these bytes: no diff to show
            diff = None
    return JobDetail(row, diff)
