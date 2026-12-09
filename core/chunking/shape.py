"""Which reader understood which page (ADR 0048), recorded on the document.

A page no reader matched is `none`. It is never `prose`: `prose` is what the chunker emits when it
understood nothing, so it cannot also mean "fine". Only a person declares a source prose (the source's
`expected_shape`); every other shape is detected here, never declared, because a declaration would hide
a detection failure. Pure: it takes page numbers, not documents.
"""

from collections.abc import Iterable

from core.models.shape import NONE, PageShape

__all__ = ["NONE", "PageShape", "detect_shapes"]


def detect_shapes(
    pages: Iterable[int], matrix_pages: frozenset[int], class_list_page: int | None
) -> tuple[PageShape, ...]:
    """One entry per (page, reader that matched); a page nothing matched has the single entry `none`."""
    out: list[PageShape] = []
    for page in pages:
        found = [
            PageShape(page, name, name)
            for name, hit in (
                ("matrix", page in matrix_pages),
                ("class_list", page == class_list_page),
            )
            if hit
        ]
        out += found or [PageShape(page, NONE, None)]
    return tuple(out)
