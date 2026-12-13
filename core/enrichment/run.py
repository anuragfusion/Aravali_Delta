"""Enrich only what changed: the call count follows the edit, not the size of the document."""

import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import structlog

from core.enrichment.deterministic import enrich
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.provenance import CARRIED, Prov, to_json
from core.enrichment.reference import Context, Reference
from core.enrichment.tier3_classifier import (
    Classifier,
    OversizedReplyError,
    Tagged,
    classify_batch,
    is_classifiable,
)
from core.llm.errors import OffSchemaError, OutputTruncatedError
from core.models.ingest import IncomingChunk

CLASSIFIER_CONFIDENCE = 0.8  # VERIFY: a fixed placeholder, not a measurement (docs/verify.md)
FAILED = "enrichment_failed: classifier"  # the reply was not valid for the schema
SKIPPED = "enrichment_failed: classifier_row_skipped"  # valid reply, no usable answer for this row
TRUNCATED = "enrichment_failed: classifier_output_truncated"  # cut off at max_tokens
OVERSIZED = "enrichment_failed: classifier_reply_oversized"  # more tags than rows

log = structlog.get_logger()


@dataclass(frozen=True)
class KnownHashes:
    """Read before the transaction: chunks the ledger already holds need no enrichment at all.
    `live` COUNTS copies: one key printed twice is two live rows with one hash (docs/02 `slot_key`)."""

    live: Mapping[str, int] = field(default_factory=Counter)
    quarantined: frozenset[str] = frozenset()  # quarantined for a reason a retry cannot fix


def not_in_ledger(chunks: Sequence[IncomingChunk], known: KnownHashes) -> list[int]:
    """Indices of the chunks the ledger does not already hold, counted as the delta engine pairs
    them: per hash, the first `live[hash]` copies are held, every later copy is new."""
    held = Counter(known.live)
    out: list[int] = []
    for i, c in enumerate(chunks):
        if c.chunk_hash in known.quarantined:
            continue
        if held[c.chunk_hash] > 0:
            held[c.chunk_hash] -= 1
        else:
            out.append(i)
    return out


@dataclass(frozen=True)
class Env:
    gateway: Classifier
    ref: Reference
    ctx: Context
    scope: Any
    batch_size: int = 20
    enabled: bool = True  # tier 3 off: tiers 1 and 2 only, no model call (ADR 0035)


ASK_AGAIN = (
    2  # extra asks for rows the model skipped; a row it still will not answer is quarantined
)


def _reason(exc: OffSchemaError) -> str:
    if isinstance(exc, OutputTruncatedError):
        return TRUNCATED
    return OVERSIZED if isinstance(exc, OversizedReplyError) else FAILED


async def _classify(
    env: Env, chunks: list[IncomingChunk], again: int = ASK_AGAIN, retry_whole: bool = False
) -> list[Tagged | str]:
    """A batch the model answered off-schema is retried once in halves; a single row that still
    fails is undetermined. A row the model skipped is asked again on its own, up to ASK_AGAIN times.
    A gateway or network error is NOT caught: the job fails and the worker retries it."""
    try:
        tags: list[Tagged | str | None] = list(await classify_batch(env.gateway, chunks, env.scope))
    except OffSchemaError as exc:
        if retry_whole:  # a runaway reply is random: one more whole call is cheaper than halving
            return await _classify(env, chunks, again)
        if len(chunks) == 1:
            return [_reason(exc)]
        mid = len(chunks) // 2
        return await _classify(env, chunks[:mid], again) + await _classify(env, chunks[mid:], again)
    missing = [i for i, t in enumerate(tags) if t is None]
    if missing and again:
        redo = await _classify(env, [chunks[i] for i in missing], again - 1)
        for i, t in zip(missing, redo, strict=True):
            tags[i] = t
    return [SKIPPED if t is None else t for t in tags]


def _apply(chunk: IncomingChunk, tag: Tagged | str) -> IncomingChunk:
    if isinstance(tag, str):
        return replace(chunk, is_quarantined=True, quarantine_reason=tag)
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
    chunks: list[IncomingChunk],
    known: KnownHashes,
    env: Env,
    todo: Sequence[int] | None = None,
    *,
    classify: bool = True,
) -> list[IncomingChunk]:
    """Tiers 1 to 3. A chunk the ledger already holds comes back untouched (the delta engine only
    marks it seen). Everything else is enriched deterministically, then the rest go to the
    classifier `batch_size` at a time. A chunk quarantined on the way never reaches the model.
    `todo` names the chunks to enrich instead (a re-enrich, ADR 0044); the rest come back untouched.
    `classify=False` never asks the model: a re-enrich carries what it wrote (`carry_model_output`)."""
    out = list(chunks)
    # the title is found among ALL of today's chunks (an unchanged title chunk is not re-enriched, but
    # it still names the scope of the chunks that are); a model reading's copy of the title is not a
    # second title (ADR 0056), or two titles would mean no scope at all
    rule = [c for c in chunks if c.reader_version is None]
    ctx = replace(env.ctx, document_scope=find_doc_scope(rule, env.ref, env.ctx))
    todo = not_in_ledger(chunks, known) if todo is None else list(todo)
    for i in todo:
        out[i] = enrich(chunks[i], env.ref, ctx)
    ready = [
        i
        for i in todo
        if classify and env.enabled and not out[i].is_quarantined and is_classifiable(out[i])
    ]
    log.info("enrich.classify", state="start", todo=len(todo), to_classify=len(ready))
    t0 = time.monotonic()
    for start in range(0, len(ready), env.batch_size):
        part = ready[start : start + env.batch_size]
        tags = await _classify(env, [out[i] for i in part], retry_whole=True)
        log.info(
            "enrich.classify",
            state="batch",
            done=min(start + env.batch_size, len(ready)),
            of=len(ready),
            s=round(time.monotonic() - t0, 1),
        )
        for i, tag in zip(part, tags, strict=True):
            out[i] = _apply(out[i], tag)
    return out


def carry_model_output(chunk: IncomingChunk, held: Mapping[str, Any]) -> IncomingChunk:
    """A re-enriched chunk with what a model (or a person) wrote on its live revision carried over
    unchanged (ADR 0044): re-enrich re-derives the deterministic tiers only. `held` is the live
    revision's enrichment form (`fetch_enrichment_forms`): `dk`, `cond`, `prov`."""
    old = held.get("prov") or {}
    prov = {k: v for k, v in chunk.provenance.items() if (v or {}).get("method") not in CARRIED}
    prov |= {k: v for k, v in old.items() if (v or {}).get("method") in CARRIED}
    return replace(chunk, document_kind=held.get("dk"), conditionality=held.get("cond"),
                   provenance=prov)  # fmt: skip
