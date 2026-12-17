"""Enrich only what changed: the call count follows the edit, not the size of the document."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from core.enrichment.deterministic import enrich
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.provenance import CARRIED
from core.enrichment.reference import Context, Reference
from core.models.ingest import IncomingChunk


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
    """Tiers 1 and 2 only: no model call (the tier-3 classifier went with ADR 0056)."""

    ref: Reference
    ctx: Context


async def enrich_all(
    chunks: list[IncomingChunk],
    known: KnownHashes,
    env: Env,
    todo: Sequence[int] | None = None,
) -> list[IncomingChunk]:
    """Tiers 1 and 2, in code. A chunk the ledger already holds comes back untouched (the delta engine
    only marks it seen); everything else is enriched deterministically. `todo` names the chunks to
    enrich instead (a re-enrich, ADR 0044); the rest come back untouched."""
    out = list(chunks)
    # the title is found among ALL chunks (an unchanged title chunk is not re-enriched, but it still
    # names the scope of the chunks that are)
    ctx = replace(env.ctx, document_scope=find_doc_scope(chunks, env.ref, env.ctx))
    todo = not_in_ledger(chunks, known) if todo is None else list(todo)
    for i in todo:
        out[i] = enrich(chunks[i], env.ref, ctx)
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
