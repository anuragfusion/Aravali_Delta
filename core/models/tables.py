"""Marks a reader measures on a page, and the findings a reader reports."""

from dataclasses import dataclass

from core.models.blocks import BBox


@dataclass(frozen=True)
class Mark:
    """Something in a cell that carries appetite: a coloured shape, a coloured glyph, or a symbol or
    letter whose meaning a text key gives. `symbol` is "" for a shape."""

    box: BBox
    colour: str  # 'rrggbb', or "" when only the symbol means something
    page: int
    symbol: str = ""


@dataclass(frozen=True)
class Finding:
    severity: str  # 'error' quarantines the table; 'warn' and 'info' are reported
    code: str
    message: str
    page: int = 0
