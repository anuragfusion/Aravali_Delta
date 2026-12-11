"""What a document looks like, measured from the document itself (ADR 0050)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    """How a run of text is set. Runs in one style read as the same kind of text."""

    height: int  # the run's box height, to the nearest point (the reported font size reads 1.0)
    bold: bool
    font: str | None  # the family, without a subset prefix or a weight
    colour: str | None  # 'rrggbb'


@dataclass(frozen=True)
class DocumentProfile:
    body: Style | None  # the style with the most characters; None when the document has no text
    body_share: float  # the body style's share of all characters
    body_gap: float | None  # median gap between consecutive body lines, in points
    styles: tuple[tuple[Style, int], ...]  # the most used styles with their characters, most first
