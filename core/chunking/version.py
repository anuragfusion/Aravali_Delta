"""The versions a run is stamped with. A different version restarts a pending retirement (ADR 0006).

Bump CHUNKER_VERSION whenever chunking output changes for the same document (a golden diff someone
approved). The normaliser version lives with the normaliser and is re-exported here so a run reads
both from one place.
"""

from core.hashing.normalise import NORMALISER_VERSION
from core.models.blocks import ParsedDocument
from core.models.ingest import Versions

# c2: class lists become one row per class (ADR 0041)
# c3: a restriction printed in a class label is split from its name (ADR 0043)
# c4: the shape each page was read as is recorded on the document (ADR 0048); chunk output is unchanged,
#     the bump is what lets a re-baseline of the same bytes record it
# c5: a one-colour unlabelled grid with no key is decoration, not a matrix (no quarantined table_block)
# c6: chunk output unchanged; lets a re-baseline retire quarantined orphans (ADR 0044 addendum 2026-12-10)
# c7: a heading line keeps only the heading-size words; a first item beside it goes to the text
# c8: a ruled table's notes zone ends at its rules; a header caveat word is never also a row note
#     (ADR 0024 addendum 2026-12-12)
# c9: prose only; the pattern table, class-list and legend chunkers are gone (ADR 0056 layer A)
CHUNKER_VERSION = "c9"


def versions_for(doc: ParsedDocument) -> Versions:
    return Versions(f"{doc.parser}/{doc.parser_version}+{CHUNKER_VERSION}", NORMALISER_VERSION)
