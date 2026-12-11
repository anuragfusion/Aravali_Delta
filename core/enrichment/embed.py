"""Embed only what needs a vector: chunks that will go live and are not already stored.

The call count follows the edit, not the size of the document: 42 chunks with one changed make one
`embed` call carrying one text. `embed` has no fallback (ADR 0003), so an outage raises and the job
fails with nothing written (the classifier's gateway errors behave the same way).
"""

from typing import Any, Protocol

from core.config.settings import Settings
from core.enrichment.run import KnownHashes, not_in_ledger
from core.enrichment.tier1_structural import lexical_text
from core.models.ingest import Embedding, IncomingChunk, VectorInput, will_be_live


def embedding_identity(settings: Settings) -> Embedding:
    """What a vector row records. Refuses a blank model: a vector must say what made it."""
    if not settings.embedding_model.strip():
        raise ValueError(
            "EMBEDDING_MODEL is not set: refusing to write a vector that names no model"
        )
    return Embedding(settings.embedding_model, settings.embedding_version)


class Embedder(Protocol):
    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]: ...


# VERIFY: the guide label, heading path and text are what gets embedded (docs/verify.md, ADR 0053)
def embedding_text(stable_path: str, text: str, label: str = "") -> str:
    """The guide's label, the heading chain and the text: a row's own words rarely say which table or
    section it is in, nor which of several same-template guides (core/enrichment/guide_label.py)."""
    return f"{label}\n{stable_path}\n{text}" if label else f"{stable_path}\n{text}"


async def embed_new(  # noqa: PLR0913 - the ports and the one label, by name
    gateway: Embedder,
    chunks: list[IncomingChunk],
    known: KnownHashes,
    scope: Any,
    batch_size: int,
    label: str = "",
) -> dict[str, VectorInput]:
    """chunk_hash -> vector, for chunks that will be live and are not already live in the ledger."""
    todo: dict[str, IncomingChunk] = {}
    for i in not_in_ledger(chunks, known):  # a second copy of a live hash is new, and needs one
        c = chunks[i]
        if will_be_live(c):
            todo.setdefault(c.chunk_hash, c)
    items = list(todo.values())
    out: dict[str, VectorInput] = {}
    for start in range(0, len(items), batch_size):
        part = items[start : start + batch_size]
        vectors = await gateway.llm_embed(
            [embedding_text(c.stable_path, c.text, label) for c in part], scope
        )
        for c, vec in zip(part, vectors, strict=True):
            out[c.chunk_hash] = VectorInput(tuple(vec), lexical_text(c.stable_path, c.text))
    return out
