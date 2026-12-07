"""Tier 3: tag chunks with document kind, polarity and conditionality, in batches (docs/05).

The model sees chunk text only as delimited data and answers in a fixed enum schema that has no
field for a jurisdiction, an authority or a tenant (invariant 12). It must copy the words that
support a tag; code checks the copy is really in that chunk, and a tag it cannot check is dropped to
`unspecified`. `unspecified` is a determined answer, never a failure and never read as a value.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from core.llm.errors import OffSchemaError
from core.models.ingest import IncomingChunk

SYSTEM = (
    "You tag rows from an insurance carrier's appetite guide. For each row return its id, the "
    "document_kind, the polarity of the appetite it states, and whether the statement is hedged "
    "(conditional: 'subject to', 'may', 'depends'). Copy, word for word, the words in that row that "
    "support your tags into evidence. If the row does not clearly say it, answer 'unspecified': never "
    'guess. Return JSON only, shaped {"tags": [{"id": 0, "document_kind": "appetite", '
    '"polarity": "target", "conditional": "no", "evidence": "..."}]}.'
)


class ChunkTag(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a field the schema does not name is off-schema
    id: int
    document_kind: Literal["appetite", "guideline", "rate", "marketing", "unspecified"]
    polarity: Literal["target", "acceptable", "restricted", "declined", "unspecified"]
    conditional: Literal["yes", "no", "unspecified"]
    evidence: str


class TagBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[ChunkTag]


class Classifier(Protocol):
    async def llm_classify(
        self, system: str, data_text: str, schema: type[TagBatch], scope: Any
    ) -> TagBatch: ...


@dataclass(frozen=True)
class Tagged:
    """None means unspecified. `evidence` is set only when something was claimed."""

    document_kind: str | None = None
    polarity: str | None = None
    conditional: bool | None = None
    evidence: str | None = None


# VERIFY: table rows leave document_kind and conditionality NULL; nothing reads them today (docs/verify.md)
def is_classifiable(chunk: IncomingChunk) -> bool:
    """A table row with cells already has its appetite from the table read (ADR 0035): the model's
    chunk-level tags add nothing there and fail on mixed-column rows. Everything else is tagged."""
    return not (chunk.chunk_kind == "table_row" and chunk.cells)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _supported(evidence: str, text: str) -> bool:
    n = _norm(evidence)
    return bool(n) and f" {n} " in f" {_norm(text)} "


def _pick(value: str) -> str | None:
    return None if value == "unspecified" else value


def _tagged(tag: ChunkTag, text: str) -> Tagged:
    claims = (tag.document_kind, tag.polarity, tag.conditional)
    if all(c == "unspecified" for c in claims):
        return Tagged()
    if not _supported(tag.evidence, text):
        return Tagged()  # no verifiable words, so no tag
    return Tagged(
        _pick(tag.document_kind),
        _pick(tag.polarity),
        None if tag.conditional == "unspecified" else tag.conditional == "yes",
        tag.evidence,
    )


def _payload(chunks: list[IncomingChunk]) -> str:
    """JSON rows, with '<' escaped so chunk text can never close the <data> block."""
    rows = [{"id": i, "text": c.text} for i, c in enumerate(chunks)]
    return json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")


class OversizedReplyError(OffSchemaError):
    """More tags than rows were sent: valid JSON, finish=stop, and still not an answer (a real Chubb reply
    gave 71 tags for 8 rows). Never trusted; the batch is asked again whole (it is random, not the input)."""


async def classify_batch(
    gateway: Classifier, chunks: list[IncomingChunk], scope: Any
) -> list[Tagged | None]:
    """One call. An entry is None when the model did not answer for that row (or answered twice):
    that row's enrichment FAILED and is not the same as `unspecified`. An id the model invented is
    ignored. An off-schema reply raises OffSchemaError for the caller to handle."""
    batch = await gateway.llm_classify(SYSTEM, _payload(chunks), TagBatch, scope)
    if len(batch.tags) > len(chunks):
        raise OversizedReplyError(f"{len(batch.tags)} tags for {len(chunks)} rows")
    seen: dict[int, list[ChunkTag]] = {}
    for tag in batch.tags:
        seen.setdefault(tag.id, []).append(tag)
    return [
        _tagged(seen[i][0], c.text) if len(seen.get(i, [])) == 1 else None
        for i, c in enumerate(chunks)
    ]
