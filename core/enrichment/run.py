"""Enrich only what changed: the call count follows the edit, not the size of the document."""

from dataclasses import dataclass, replace
from typing import Any

from core.enrichment.deterministic import enrich
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.provenance import Prov, to_json
from core.enrichment.reference import Context, Reference
from core.enrichment.tier3_classifier import Classifier, Tagged, classify_batch
from core.llm.errors import OffSchemaError
from core.models.ingest import IncomingChunk

CLASSIFIER_CONFIDENCE = 0.8  # VERIFY: a fixed placeholder, not a measurement (docs/verify.md)
FAILED = "enrichment_failed: classifier"


@dataclass(frozen=True)
class KnownHashes:
    """Read before the transaction: chunks the ledger already holds need no enrichment at all."""

    live: frozenset[str] = frozenset()
    quarantined: frozenset[str] = frozenset()  # quarantined for a reason a retry cannot fix


@dataclass(frozen=True)
class Env:
    gateway: Classifier
    ref: Reference
    ctx: Context
    scope: Any
    batch_size: int = 20


async def _classify(env: Env, chunks: list[IncomingChunk]) -> list[Tagged | None]:
    """A batch the model answered off-schema is retried once in halves; a single row that still
    fails is undetermined. A gateway or network error is NOT caught: the job fails and retries."""
    try:
        return await classify_batch(env.gateway, chunks, env.scope)
    except OffSchemaError:
        if len(chunks) == 1:
            return [None]
        mid = len(chunks) // 2
        return await _classify(env, chunks[:mid]) + await _classify(env, chunks[mid:])


def _apply(chunk: IncomingChunk, tag: Tagged | None) -> IncomingChunk:
    if tag is None:
        return replace(chunk, is_quarantined=True, quarantine_reason=FAILED)
    prov = dict(chunk.provenance)
    fields = {
        "document_kind": tag.document_kind,
        "polarity": tag.polarity,
        "conditionality": tag.conditional,
    }
    for name, value in fields.items():
        if value is not None:
            prov[name] = to_json(
                {name: Prov(value, "classifier", CLASSIFIER_CONFIDENCE, tag.evidence)}
            )[name]
    return replace(
        chunk, document_kind=tag.document_kind, conditionality=tag.conditional, provenance=prov
    )


async def enrich_all(
    chunks: list[IncomingChunk], known: KnownHashes, env: Env
) -> list[IncomingChunk]:
    """Tiers 1 to 3. A chunk the ledger already holds comes back untouched (the delta engine only
    marks it seen). Everything else is enriched deterministically, then the rest go to the
    classifier `batch_size` at a time. A chunk quarantined on the way never reaches the model."""
    out = list(chunks)
    # the title is found among ALL chunks (an unchanged title chunk is not re-enriched, but it still
    # names the scope of the chunks that are)
    ctx = replace(env.ctx, document_scope=find_doc_scope(chunks, env.ref, env.ctx))
    todo = [i for i, c in enumerate(chunks) if c.chunk_hash not in known.live | known.quarantined]
    for i in todo:
        out[i] = enrich(chunks[i], env.ref, ctx)
    ready = [i for i in todo if not out[i].is_quarantined]
    for start in range(0, len(ready), env.batch_size):
        part = ready[start : start + env.batch_size]
        tags = await _classify(env, [out[i] for i in part])
        for i, tag in zip(part, tags, strict=True):
            out[i] = _apply(out[i], tag)
    return out
