"""The states a document names in its own title apply to the whole document (docs/verify.md).

The Hartford's state guides state their states once, in a 40-character title ("Small Business
Appetite Guide - Arizona"), and the class lists that follow say nothing about states: without this a
state filter never finds them. It is narrow on purpose: ONE short chunk on the FIRST page that names
whole states. Two such titles, a long chunk, a title on a later page, or a part of a state ("New York
City", "(excludes NYC)") give no scope at all, and the document is left as it was.
"""

from core.enrichment.jurisdictions import resolve
from core.enrichment.reference import Context, DocScope, Reference
from core.models.ingest import IncomingChunk

# VERIFY: a title is a chunk of at most 120 characters on the first page (docs/verify.md)
TITLE_MAX_CHARS = 120


def find_doc_scope(chunks: list[IncomingChunk], ref: Reference, ctx: Context) -> DocScope | None:
    pages = [c.page_start for c in chunks if c.page_start is not None]
    if not pages:
        return None
    first = min(pages)
    titles = []
    for c in chunks:
        if c.page_start != first or c.is_quarantined or len(c.text) > TITLE_MAX_CHARS:
            continue
        r = resolve(c.text, ref, ctx)
        if r.mode == "explicit_inclusion" and r.jurisdictions and not r.exclusions:
            titles.append((c, r))
    if len(titles) != 1:  # none, or two that may disagree: assume nothing
        return None
    c, r = titles[0]
    return DocScope(r.jurisdictions, c.text, first, c.chunk_hash)
