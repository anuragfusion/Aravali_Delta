"""What was read of one document's structure (ADR 0056): pure data, made by core/reading.py, turned
into chunks by core/chunking/structure_chunks.py."""

from dataclasses import dataclass

from core.parsing.outline import Outline
from core.parsing.page_index import PageIndex
from core.parsing.structure_schema import PageStructure


@dataclass(frozen=True)
class Readings:
    """A document's outline and, per page, the reads there are (in read order; a page may have none)."""

    version: str  # the reader version (core/reading.py `structure_version`)
    indexes: dict[int, PageIndex]
    outline: Outline
    pages: dict[int, tuple[PageStructure, ...]]
