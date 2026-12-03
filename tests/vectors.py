"""Stand-in vectors for tests that are about bookkeeping, not about retrieval. 3 dimensions."""

from collections.abc import Iterable

from core.models.ingest import Embedding, IncomingChunk, VectorInput

EMB = Embedding("test-model", "t1")
DECIDED = {
    "scope_resolution": {"value": "unknown"}
}  # enrichment decided the scope: nothing to expand


def vectors_for(chunks: Iterable[IncomingChunk]) -> dict[str, VectorInput]:
    return {c.chunk_hash: VectorInput((0.1, 0.2, 0.3), c.text.lower()) for c in chunks}


def with_vectors(*chunks: IncomingChunk) -> dict[str, object]:
    """The two IngestRequest fields that make a chunk eligible to go live."""
    return {"vectors": vectors_for(chunks), "embedding": EMB}
