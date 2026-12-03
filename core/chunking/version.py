"""The versions a run is stamped with. A different version restarts a pending retirement (ADR 0006).

Bump CHUNKER_VERSION whenever chunking output changes for the same document (a golden diff someone
approved). The normaliser version lives with the normaliser and is re-exported here so a run reads
both from one place.
"""

from core.hashing.normalise import NORMALISER_VERSION
from core.models.blocks import ParsedDocument
from core.models.ingest import Versions

CHUNKER_VERSION = "c1"


def versions_for(doc: ParsedDocument) -> Versions:
    return Versions(f"{doc.parser}/{doc.parser_version}+{CHUNKER_VERSION}", NORMALISER_VERSION)
