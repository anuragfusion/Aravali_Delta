"""The reference data enrichment reads, passed in as plain values (no database here)."""

from dataclasses import dataclass
from datetime import date

from core.models.reference import Jur, Reference

__all__ = ["Context", "DocScope", "Jur", "Reference"]


@dataclass(frozen=True)
class DocScope:
    """The states a document names in its own title: they apply to every chunk of it that says nothing
    about states itself. `evidence` is the title's words; `chunk_hash` is the title chunk (it states its
    own scope and is never marked inherited)."""

    jurisdictions: tuple[str, ...]
    evidence: str
    page: int
    chunk_hash: str
    partial: str | None = None  # the title covers part of the state: its own words (ADR 0043)


@dataclass(frozen=True)
class Context:
    """What the source says about the document, before any text is read (tier 1)."""

    country: str | None = None  # "US" | "CA"; abbreviations are only read against this
    lob: str | None = None
    document_date: tuple[date, str] | None = None  # (date, evidence) from the cover, if stated
    document_scope: DocScope | None = None  # states named in the document's title
