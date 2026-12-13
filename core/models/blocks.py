"""What a PDF parser hands us, independent of the parser. Geometry is kept all the way through:
flattening to text early is where table structure is lost (docs/decisions/0015).

Coordinates are points, origin top-left, y grows downward.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BBox:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    def overlaps(self, other: "BBox", pad: float = 0.0) -> bool:
        return not (
            self.x1 + pad < other.x0
            or other.x1 + pad < self.x0
            or self.y1 + pad < other.y0
            or other.y1 + pad < self.y0
        )

    def union(self, other: "BBox") -> "BBox":
        return BBox(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )


@dataclass(frozen=True)
class Word:
    """A run of text as the parser reports it (a word or a short phrase), with its geometry."""

    text: str
    box: BBox
    rotation: float = 0.0  # degrees, clockwise on screen; 0 is ordinary horizontal text
    bold: bool = False
    colour: str | None = None  # the text's own fill colour, 'rrggbb'
    font: str | None = None  # the font's name as the parser reports it; a subset prefix may lead


@dataclass(frozen=True)
class Glyph:
    """One character and its advance box: from the pen position to the pen position plus the
    glyph's advance, so the gap between two boxes is the offset the PDF placed there."""

    char: str
    box: BBox


@dataclass(frozen=True)
class Shape:
    """A drawn path. `fill` and `stroke` are 'rrggbb' or None."""

    box: BBox
    fill: str | None
    stroke: str | None


@dataclass(frozen=True)
class Line:
    """A straight horizontal or vertical rule."""

    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class Page:
    number: int
    width: float
    height: float
    words: tuple[Word, ...]
    shapes: tuple[Shape, ...]
    lines: tuple[Line, ...] = ()


@dataclass(frozen=True)
class ProseSection:
    """Paragraphs under the heading above them: a structured block with its structural path."""

    heading: str
    paras: tuple[str, ...]
    page: int  # the page its text began on, the citation page: a section never spans a page break


@dataclass(frozen=True)
class ParsedDocument:
    pages: tuple[Page, ...]
    parser: str
    parser_version: str
    reader: str | None = None  # ADR 0056: the structure reader's version when it read this document
