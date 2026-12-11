"""Give every live chunk of the named GLOBAL carriers a vector at the embedding generation in force
(ADR 0053): the operator's backfill after a change to what is embedded. Each source's chunks are
embedded with its guide label (core/enrichment/guide_label.py), written through the database's own
vector writer, and the carrier's corpus epoch moves once per source, so cache tokens move with them.
The label's title is read from the bytes the source's last write stored, by the parser in force, as an
ingest reads it: the ledger does not keep the chunker's order, so its rows cannot say which heading
came first (generation e3). So the backfill needs the object store as well as the database.
Idempotent: a chunk that already has a vector at this generation is skipped.

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.reembed --carrier "The Hartford" [--carrier ...]
    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.reembed --all-global [--dry-run] [--batch 16]

An operator names the carriers, or says `--all-global` on purpose. Tenant content is not touched here.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import httpx

from core.config.settings import DbRole, Settings, get_settings
from core.db import AsyncEngine, create_engine, plain_session
from core.db.repositories import ledger, vectors
from core.db.repositories.documents import fetch_global_source_carriers
from core.db.repositories.reference import fetch_carrier_name
from core.db.repositories.runs import fetch_last_write
from core.enrichment.embed import Embedder, embedding_identity, embedding_text
from core.enrichment.guide_label import guide_label
from core.enrichment.tier1_structural import lexical_text
from core.ingest import IngestRefused, authority_for, derive_chunks
from core.llm.client import LlmGateway
from core.models.context import GLOBAL, CallScope
from core.models.ingest import VectorInput
from core.storage.ports import ObjectStore
from core.storage.s3 import S3Store

AUTHORITY = authority_for(GLOBAL, "carrier_site")  # what an ingest of a GLOBAL source chunks as


@dataclass(frozen=True)
class Ports:
    """What a backfill reads and writes through."""

    engine: AsyncEngine
    gateway: Embedder
    store: ObjectStore  # the bytes each source's last write stored: its guide's title is read there
    settings: Settings


async def sources_of(engine: AsyncEngine, carriers: Sequence[str] | None) -> list[tuple[UUID, UUID, str]]:  # fmt: skip
    """(source, carrier, carrier name) for the named carriers, or for every GLOBAL carrier if None."""
    async with plain_session(engine) as s:
        out = []
        for source, carrier in sorted((await fetch_global_source_carriers(s)).items(), key=str):
            name = await fetch_carrier_name(s, carrier) or ""
            if carriers is None or name in carriers:
                out.append((source, carrier, name))
        return out


async def stored_label(ports: Ports, source: UUID, name: str) -> str:
    """The label an ingest of the source's stored bytes gives (ADR 0053), read by the same path. Not
    from the ledger: every chunk's ordinal there is 0, so its rows cannot say which heading came first.
    No write, or bytes the chunker refuses: the carrier's name alone."""
    async with plain_session(ports.engine) as s:
        last = await fetch_last_write(s, source)
    if last is None:
        return guide_label(name, [])
    data = await ports.store.get(GLOBAL, last.object_key)
    try:
        _, _, chunks = await derive_chunks(ports.settings, data, AUTHORITY)
    except IngestRefused:
        return guide_label(name, [])
    return guide_label(name, chunks)


async def backfill_source(ports: Ports, source: UUID, carrier: UUID, name: str) -> int:
    """Vectors written for one source at the generation in force; 0 when nothing was missing. Read,
    then the parse and the model calls with no session open, then one write, as an ingest does."""
    settings = ports.settings
    async with plain_session(ports.engine) as s:
        live = await vectors.fetch_live_texts(s, source, settings.embedding_version)
    todo = [c for c in live if not c.has_vector]
    if not todo:
        return 0
    label = await stored_label(ports, source, name)
    texts = [embedding_text(c.stable_path, c.text, label) for c in todo]
    scope = CallScope(GLOBAL, str(uuid4()))
    vecs: list[list[float]] = []
    for start in range(0, len(texts), settings.embed_batch_size):
        vecs += await ports.gateway.llm_embed(texts[start : start + settings.embed_batch_size], scope)  # fmt: skip
    rows = [
        (c.chunk_id, VectorInput(tuple(v), lexical_text(c.stable_path, c.text)))
        for c, v in zip(todo, vecs, strict=True)
    ]
    async with plain_session(ports.engine) as s:
        # one epoch per source, as an ingest moves it (core/hashing/apply.py `_epoch_scope`)
        epoch = await ledger.touch_corpus_epoch(s, f"{GLOBAL}:{carrier}", GLOBAL)
        await vectors.insert_vectors(s, rows, embedding_identity(settings), epoch)
    return len(rows)


async def run(args: argparse.Namespace) -> int:
    # small calls: a bulk backfill on a local model must stay under the gateway's timeout
    settings = get_settings().model_copy(update={"embed_batch_size": args.batch})
    embedding_identity(settings)  # refuses a blank model before anything is read
    engine = create_engine(settings, DbRole.GLOBAL)
    found = await sources_of(engine, None if args.all_global else args.carrier)
    print(f"generation {settings.embedding_version}; {len(found)} sources")
    total = 0

    async def sink(
        _record: Any,
    ) -> None:  # spend records: the gateway's own path records nothing here
        return None

    async with httpx.AsyncClient(timeout=120) as http:
        ports = Ports(engine, LlmGateway(settings, http, sink), S3Store(settings), settings)
        for source, carrier, name in found:
            if args.dry_run:
                async with plain_session(engine) as s:
                    live = await vectors.fetch_live_texts(s, source, settings.embedding_version)
                n = sum(1 for c in live if not c.has_vector)
            else:
                n = await backfill_source(ports, source, carrier, name)
            total += n
            print(f"{name[:30]:30} {source}  {'missing' if args.dry_run else 'written'} {n}")
    await engine.dispose()
    print(f"{'missing' if args.dry_run else 'written'} {total} vectors")
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Backfill vectors at the embedding generation in force."
    )
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--carrier", action="append", help="a GLOBAL carrier's name; repeat for more")
    who.add_argument("--all-global", action="store_true", help="every GLOBAL carrier, on purpose")
    p.add_argument("--dry-run", action="store_true", help="count what is missing, write nothing")
    p.add_argument("--batch", type=int, default=16, help="chunks per embedding call (default 16)")
    return p.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))
