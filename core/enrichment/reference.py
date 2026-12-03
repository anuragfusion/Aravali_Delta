"""The reference data enrichment reads, passed in as plain values (no database here)."""

from dataclasses import dataclass
from datetime import date

from core.models.reference import Jur, Reference

__all__ = ["Context", "Jur", "Reference"]


@dataclass(frozen=True)
class Context:
    """What the source says about the document, before any text is read (tier 1)."""

    country: str | None = None  # "US" | "CA"; abbreviations are only read against this
    lob: str | None = None
    document_date: tuple[date, str] | None = None  # (date, evidence) from the cover, if stated
