"""The states a document names in its own title apply to the whole document (docs/verify.md).

The Hartford's state guides state their states once, in a 40-character title ("Small Business
Appetite Guide - Arizona"), and the class lists that follow say nothing about states: without this a
state filter never finds them. It is narrow on purpose: ONE short chunk on the FIRST page that names
whole states. Two such titles, a long chunk, or a title on a later page give no scope at all, and the
document is left as it was.

A title naming a part of a state ("New York City", "New York State (excludes NYC)") gives that state,
marked `partial` in the title's own words: the guide speaks about the state, never for all of it, so its
rows are never `confirmed` (ADR 0043). A part of a state named beside another state gives nothing.
"""

import re

from core.enrichment.jurisdictions import find_hits, resolve
from core.enrichment.reference import Context, DocScope, Reference
from core.models.ingest import IncomingChunk

# VERIFY: a title is a chunk of at most 120 characters on the first page (docs/verify.md)
TITLE_MAX_CHARS = 120
# VERIFY: a part of a state as a title names it, and the state it lies in (docs/verify.md, ADR 0043)
SUB_STATE_AREAS = {"new york city": "US-NY", "nyc": "US-NY"}
_AREA = re.compile(
    r"(?<![a-z])("
    + "|".join(map(re.escape, sorted(SUB_STATE_AREAS, key=len, reverse=True)))
    + r")(?![a-z])",
    re.I,
)


def _partial(text: str, ref: Reference, ctx: Context) -> tuple[tuple[str, ...], str] | None:
    """(the state, the title's words from where it names the place) when the title names a part of a
    state and no other state; None when it names no part of a state, or another state too."""
    m = _AREA.search(text)
    if m is None:
        return None
    state = SUB_STATE_AREAS[m.group().lower()]
    rest = text[: m.start()] + " " * len(m.group()) + text[m.end() :]
    hits = find_hits(rest, ref, ctx.country)
    if any(h.code != state for h in hits):
        return None
    named = [text.lower().find(j.name.lower()) for j in ref.jurisdictions if j.code == state]
    start = min([h.start for h in hits] + [i for i in named if i >= 0] + [m.start()])
    return (state,), text[start:].strip()


def _title(
    c: IncomingChunk, ref: Reference, ctx: Context
) -> tuple[tuple[str, ...], str | None] | None:
    part = _partial(c.text, ref, ctx)
    if part is not None:
        return part
    if _AREA.search(c.text):
        return None  # a part of a state beside another state: no scope at all
    r = resolve(c.text, ref, ctx)
    if r.mode == "explicit_inclusion" and r.jurisdictions and not r.exclusions:
        return r.jurisdictions, None
    return None


# VERIFY: a line of its own saying "Available in all 50 states" states the guide's territory (ADR 0072)
# Narrow on purpose: a licence ("licensed in all 50 states") says where the carrier may write, a class's
# value ("Lite MFG: All states") speaks for one class, and a qualified line is no statement at all.
_AVAILABLE_EVERYWHERE = re.compile(
    r"^\s*available\s+in\s+all\s+(?:50|fifty)\s+(?:u\.?s\.?\s+)?states\.?\s*$", re.I | re.M
)


def _stated_territory(chunks: list[IncomingChunk], ref: Reference, ctx: Context) -> DocScope | None:
    """ADR 0072 decision 5: the guide's own unhedged line that it is available in all states."""
    for c in chunks:
        if c.is_quarantined or c.page_start is None:
            continue
        for m in _AVAILABLE_EVERYWHERE.finditer(c.text):
            line = m.group().strip()
            r = resolve(line, ref, ctx)
            if r.mode == "explicit_inclusion" and r.jurisdictions and not r.exclusions:
                return DocScope(r.jurisdictions, line, c.page_start, c.chunk_hash)
    return None


def find_doc_scope(chunks: list[IncomingChunk], ref: Reference, ctx: Context) -> DocScope | None:
    pages = [c.page_start for c in chunks if c.page_start is not None]
    if not pages:
        return None
    first = min(pages)
    titles = []
    for c in chunks:
        if c.page_start != first or c.is_quarantined or len(c.text) > TITLE_MAX_CHARS:
            continue
        if c.chunk_kind == "list":  # a reader section is built from a page's parts, never a title
            continue
        if (found := _title(c, ref, ctx)) is not None:
            titles.append((c, found))
    if not titles:  # no title names states: a territory the guide states for itself, if any
        return _stated_territory(chunks, ref, ctx)
    if len(titles) != 1:  # two that may disagree: assume nothing
        return None
    c, (states, partial) = titles[0]
    return DocScope(states, c.text, first, c.chunk_hash, partial)
