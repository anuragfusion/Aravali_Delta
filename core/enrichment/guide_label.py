"""The guide's name in front of every embedded chunk (ADR 0053): its carrier and its first-page title.

Same-template guides share most of their words: The Hartford's industry flyers carry the same
"Definition" box with different values, its state guides the same class lists. A chunk's own text and
heading rarely say which guide it is in, so a question naming the guide's subject ("for a
manufacturer") could not tell them apart. Measured by the answer-accuracy test on a copy of the corpus,
the label (each guide's title in reading order, generation e3) lifted Recall@5 by about nine points on
the development questions and eleven on the held-back ones. Pure; the title comes from the chunks the chunker made, in the order it made them: one reading of
the document. The ledger does not keep that order (every chunk's ordinal is 0), so a backfill reads the
stored bytes again rather than its rows (ops/reembed.py, ADR 0053 amended for e3).
"""

from collections.abc import Sequence
from typing import Protocol

TITLE_CHARS = 90  # the first heading of the guide, at most this long
_PLACEHOLDERS = frozenset({"Document", "Repeated page text"})  # the chunker's names for no heading


class Titled(Protocol):
    """What the label reads of a chunk the chunker made (at ingest, re-enrichment or a backfill)."""

    @property
    def chunk_kind(self) -> str: ...
    @property
    def is_quarantined(self) -> bool: ...
    @property
    def page_start(self) -> int | None: ...
    @property
    def display_path(self) -> str: ...


def guide_title(chunks: Sequence[Titled]) -> str:
    """The heading of the guide's first prose section with a heading of its own, in reading order: by
    page, and on a page in the order the chunker gave (the sort is stable)."""
    prose = [c for c in chunks if c.chunk_kind == "prose" and not c.is_quarantined]
    for c in sorted(prose, key=lambda c: c.page_start or 0):
        heading = c.display_path.split(" > ")[0].strip()
        if heading and heading not in _PLACEHOLDERS:
            return heading[:TITLE_CHARS].strip()
    return ""


def guide_label(carrier: str | None, chunks: Sequence[Titled]) -> str:
    """'The Hartford | Provide stronger coverage for your manufacturing customers.', or what of it is known."""
    return " | ".join(part for part in ((carrier or "").strip(), guide_title(chunks)) if part)
