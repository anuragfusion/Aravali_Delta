"""Which reader understood which page (ADR 0048), recorded on the document.

A page no reader matched is `none`. It is never `prose`: `prose` is what the chunker emits when it
understood nothing, so it cannot also mean "fine". Only a person declares a source prose (the source's
`expected_shape`); every other shape is detected here, never declared, because a declaration would hide
a detection failure. Pure: it takes page numbers, not documents.
"""

from collections.abc import Collection, Iterable, Mapping

from core.models.shape import NONE, PageShape

__all__ = ["NONE", "PageShape", "detect_shapes"]


def detect_shapes(
    pages: Iterable[int], found: Mapping[str, Collection[int]]
) -> tuple[PageShape, ...]:
    """One entry per (page, reader that matched); a page nothing matched has the single entry `none`.
    `found` names each reader and the pages it matched (since ADR 0056 only the page reader)."""
    out: list[PageShape] = []
    for page in pages:
        hits = [PageShape(page, name, name) for name, on in sorted(found.items()) if page in on]
        out += hits or [PageShape(page, NONE, None)]
    return tuple(out)
