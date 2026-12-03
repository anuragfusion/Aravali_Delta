"""What a chunk must have before it can be live. A missing value is a failure to determine it and
quarantines the chunk (invariant 6); a value that is determined to be empty is not missing."""

from core.models.ingest import IncomingChunk

# Citations render the page (invariant 11) and the mode gates every query (invariant 2).
_REQUIRED = {
    "table_row": ("page_start", "jurisdiction_mode"),
    "table_block": ("page_start", "jurisdiction_mode"),
    "list": ("page_start", "jurisdiction_mode"),
    "prose": ("page_start", "jurisdiction_mode"),
}


def missing_fields(chunk: IncomingChunk) -> list[str]:
    # an unknown kind (an SOP rule: its own required set is not built yet) is never waved through
    required = _REQUIRED.get(chunk.chunk_kind, ("unsupported_chunk_kind",))
    return [f for f in required if getattr(chunk, f, None) is None]
