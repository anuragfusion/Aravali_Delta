"""A reconstructed symbol-coded matrix and the findings that say whether to trust it."""

from dataclasses import dataclass, field

from core.models.blocks import BBox, Word


@dataclass(frozen=True)
class Mark:
    """Something in a cell that carries appetite: a coloured shape, a coloured glyph, or a symbol or
    letter whose meaning a text key gives. `symbol` is "" for a shape."""

    box: BBox
    colour: str  # 'rrggbb', or "" when only the symbol means something
    page: int
    symbol: str = ""
    # a ring (True) or filled (False), as the rendered page shows it; read only where two legend swatches
    # share this mark's colour (ADR 0061), None otherwise
    hollow: bool | None = None


@dataclass(frozen=True)
class LegendEntry:
    colour: str  # "" for a text-key entry
    label: str
    box: BBox
    symbol: str = ""  # "" for a swatch entry
    hollow: bool | None = None  # the swatch's fill, read only when another swatch has its colour


@dataclass(frozen=True)
class Legend:
    page: int
    entries: tuple[LegendEntry, ...]
    glyphs: tuple[tuple[str, str], ...] = ()  # ("+", "Indicates E&O")
    text_boxes: tuple[BBox, ...] = ()  # where the legend text sits, so coverage can account for it


@dataclass(frozen=True)
class Finding:
    severity: str  # 'error' quarantines the table; 'warn' and 'info' are reported
    code: str
    message: str
    page: int = 0


@dataclass(frozen=True)
class Row:
    index: int
    label: str
    detail: str
    note: str
    cy: float
    section: str = ""  # the group heading above this row, if the table has them
    code: str = (
        ""  # an industry code beside the class, under its own header ("SIC Code 3721", ADR 0061)
    )


@dataclass(frozen=True)
class Cell:
    row: int
    col: int
    mark: Mark
    modifiers: tuple[str, ...] = ()  # meanings of glyphs sitting on the mark, from the legend


@dataclass(frozen=True)
class Matrix:
    page: int
    caption: str
    columns: tuple[str, ...]
    rows: tuple[Row, ...]
    cells: tuple[Cell, ...]
    legend: Legend | None
    legend_page: int | None
    footnotes: tuple[str, ...]
    box: BBox
    accounted: tuple[Word, ...]  # words that were given a role (header, label, note, caption, ...)
    stray_marks: tuple[Mark, ...] = ()
    col_x: tuple[float, ...] = ()  # column centres, to recognise a continuation on the next page
    # a headed segment column (ADR 0059): its last group may run onto the next page
    segment_header: bool = False
    # cells that print a word beside their mark: placed, never read (ADR 0065, core/chunking/cell_text.py)
    unread: tuple[tuple[int, int], ...] = ()
    findings: list[Finding] = field(default_factory=list)

    @property
    def is_quarantined(self) -> bool:
        return any(f.severity == "error" for f in self.findings)


@dataclass(frozen=True)
class Statement:
    """One populated cell as a standalone sentence carrying both axis labels (docs PLAN, Phase C)."""

    text: str
    row: int
    col: int
    row_label: str
    column_label: str
    meaning: str
    page: int
    mark_box: BBox
    modifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClassItem:
    """One class a list names, as printed (a wrapped name joined into one)."""

    label: str
    page: int
    box: BBox
    restriction: str | None = None  # printed inside the label: "Excl General Liability" (ADR 0043)
    printed: str | None = None  # the label as printed, when `label` is its core name


@dataclass(frozen=True)
class ClassList:
    """A page that lists classes with no marks (ADR 0041). No cell rates a class: the list page's own
    sentence (`claim`) speaks for all of them, for every line the scope sentence on an earlier page names.
    So there is one level for the whole list and never a decline: absence from a list says nothing."""

    page: int
    claim: str  # e.g. "Offer our total account solution to all of these business classes."
    scope_page: int
    scope_sentence: (
        str  # e.g. "We offer all the following lines for all business classes listed ..."
    )
    lob_labels: tuple[str, ...]  # the bold lines under the scope sentence, as printed
    condition: str | None  # the page's "vary by state" sentence, carried on every row
    items: tuple[ClassItem, ...]
    consumed: tuple[BBox, ...]  # the words the list accounts for, left out of prose


@dataclass(frozen=True)
class PageAccount:
    """Where every run of text on one page ended up (the reading report, parser plan F1). A run is
    what the parser returns (a word or a short phrase); one with no letter or digit is not counted.
    `in_chunk` means its text reached a live chunk cited to the page: it measures loss, not order, so
    two merged columns still count as found."""

    page: int
    words: int
    in_table: int  # inside a table the reader read, or its legend
    quarantined: int  # inside a quarantined table, which indexes nothing
    in_chunk: int
    furniture: int  # in no chunk, and repeated page furniture
    rotated: int  # in no chunk, and rotated (prose reads only horizontal text)
    unaccounted: int  # in no chunk, for no reason the parser records
    sample: tuple[str, ...] = ()  # a few unaccounted runs, cut short, for a person to look at


@dataclass(frozen=True)
class ParseReport:
    """What a person reads to decide whether to trust a parse (and what a test pins)."""

    pages: int
    tables: int
    quarantined: int
    statements: int
    coverage: float  # share of words inside tables that were given a role
    findings: tuple[Finding, ...]

    def codes(self, severity: str | None = None) -> list[str]:
        return sorted({f.code for f in self.findings if severity in (None, f.severity)})
