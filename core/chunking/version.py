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
# c8: heading lines stacked with no text between them join into one heading (ADR 0050, F3a)
# c9: a heading is shorter than 120 characters; the rest of a longer stack is text (ADR 0050, F3b)
# c10: a heading-size label ending in a colon, its value on the baseline, is text (ADR 0050, F3c)
# c11: two columns of paragraphs read left column first (ADR 0050, F4); layout parameters pinned
#      in core/parsing/params.py (ADR 0051)
# c12: repeated text is page furniture only in a page's margins or beside a repeated mark; elsewhere it
#      stays on its page (ADR 0050, F5)
# c13: slanted type reported as a small rotation is read as a level line (ADR 0050, F6); two layout
#      parameters added (ADR 0051)
# c14: two columns whose baselines do not line up are read left column first too (ADR 0050, F4b);
#      one layout parameter added (ADR 0051)
# c15: a headed segment column is read (names at the top of their group, no rules, one may cover the
#      page) and a group runs onto the next page when that page's headed column is empty (ADR 0059)
# c16: a column of codes beside a headed column of names gives the names as the class and keeps the code
#      in the text; a group name repeated on each row is one group; a one-line legend's label ends at the
#      next swatch, and two swatches of one colour are told apart by the mark's fill on the rendered page;
#      a header cell is never a caption, and a continuation page without a title keeps the table's
#      (ADR 0061); two layout parameters added (ADR 0051)
# c17: a legend printed as coloured bullets is a key, and a bullet in one of its colours is a mark however
#      grey or white; a one-line text key counts beside a legend; a cell's "NA" is the key's "N/A"; a cell
#      printing a word beside its mark is not read (ADR 0065)
# c18: a bold line above the column headers is the table's title, never a group heading, even where it
#      starts at the label column (ADR 0065 addendum)
CHUNKER_VERSION = "c18"


def versions_for(doc: ParsedDocument) -> Versions:
    """The structure reader's version is part of the parser version (ADR 0056 ruling R4)."""
    reader = f"+{doc.reader}" if doc.reader else ""
    return Versions(
        f"{doc.parser}/{doc.parser_version}+{CHUNKER_VERSION}{reader}", NORMALISER_VERSION
    )
