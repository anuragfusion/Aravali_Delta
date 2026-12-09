"""What a reader matched on one page of a document (ADR 0048)."""

from dataclasses import dataclass

NONE = "none"  # no reader matched: NOT `prose`, which only a person declares


@dataclass(frozen=True)
class PageShape:
    page: int
    shape: str  # matrix | class_list | none
    reader: str | None  # the reader that matched; None for `none`
