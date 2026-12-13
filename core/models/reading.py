"""The key of a cached model reading of a page or of a document's outline (ADR 0056)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReadingKey:
    kind: str  # "outline" | "page"
    page_key: (
        str  # SHA-256 of what the model was shown: the page's runs and marks, its outline context
    )
    reader_version: str  # prompt and model (core/enrichment/reader_version.py)
    read_no: int  # 1, 2, ...: independent reads of the same page
