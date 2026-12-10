"""The vision reader's prompt and the JSON shape it must answer in (ADR 0018, ADR 0038).

Split from `vision.py` only to keep each file under the size cap. The model's reply is untrusted data
(invariant 12): this module says what shape it may take, `vision.py` decides what survives."""

from pydantic import BaseModel, ConfigDict, Field

PROMPT_VERSION = (
    "v3-conditions"  # v1 had no `uncertain`, v2 no `conditions`; every bake-off call records which
)

SYSTEM = (
    "You read one page of an insurance carrier's appetite guide from its image and return JSON only. "
    "Copy every label EXACTLY as printed (rows, columns, list headings, list items, legend wording). "
    "A table row is named by one or more label columns, for example a group and then an item inside "
    "it: `label` is the innermost one, `group` holds the outer ones, outermost first (empty when "
    "there are none). A group name printed once beside several rows belongs to each of those rows. "
    "Words such as 'except ...' beside a group name are the row's own label: copy them as `label`, "
    "never merge or reword. `columns` are the value headers only, left to right. "
    "A cell holds one or more marks (symbol, colour, icon or letter); its value is the printed legend "
    "wording for the mark, copied. If a cell holds more than one mark, return a list of all their "
    "wordings, never just one. If a mark is not in the legend, return "
    '{"unmapped": "<describe the mark: colour, shape, letter>"}: that is not a blank cell. '
    "A blank cell is null: never infer. `values` must have exactly one entry per column, in order. "
    'If the page shows no legend, return "legend": []: never write a legend the page does not print. '
    "Never invent a row, a column or a meaning. If you cannot tell whether a line is a label, or cannot "
    "read one whole, do not guess: put its printed text in `uncertain` and leave it out of the rest. "
    "Return: legend (key: what the symbol or colour looks like, meaning: the printed wording); tables "
    "(title, columns, rows); lists (section, heading, items) for bulleted or dashed lists of classes of "
    "business; conditions (section, heading, items) for lists of requirements a risk must meet, such "
    "as years in business, limits or controls, never classes (a heading such as 'What Good Looks Like'). "
    "Include footnote markers (*, **) as part of a value only if the legend defines them. "
    "Use EXACTLY this JSON shape and no other: "
    '{"legend": [{"key": "symbol 1", "meaning": "Meaning X"}], '
    '"tables": [{"title": "", "columns": ["Column 1", "Column 2"], '
    '"rows": [{"group": ["Group 1"], "label": "Item A", "values": ["Meaning X", null]}, '
    '{"group": [], "label": "Item B", "values": [["Meaning X", "Meaning Y"], '
    '{"unmapped": "grey triangle"}]}]}], '
    '"lists": [{"section": "", "heading": "Heading", "items": ["Item"]}], '
    '"conditions": [{"section": "", "heading": "Heading", "items": ["Requirement"]}], '
    '"uncertain": ["printed text you could not place"]}'
)


class LegendItem(BaseModel):
    key: str
    meaning: str


class Unmapped(BaseModel):
    """A mark the page shows that the legend does not name: not blank, and not a meaning."""

    model_config = ConfigDict(extra="forbid")
    unmapped: str = Field(min_length=1)


class ReadRow(BaseModel):
    label: str  # the innermost label
    values: list[str | list[str] | Unmapped | None]
    group: list[str] = Field(default_factory=list)  # the outer labels, outermost first


class ReadTable(BaseModel):
    title: str = ""
    columns: list[str]
    rows: list[ReadRow]


class ReadList(BaseModel):
    section: str = ""
    heading: str
    items: list[str]


class PageReading(BaseModel):
    legend: list[LegendItem] = Field(default_factory=list)
    tables: list[ReadTable] = Field(default_factory=list)
    lists: list[ReadList] = Field(default_factory=list)
    conditions: list[ReadList] = Field(default_factory=list)  # v3: requirements, never classes
    # text the model could not place or read whole: said, never guessed (v2). A model that is never
    # unsure of a page of small print is not reading it.
    uncertain: list[str] = Field(default_factory=list)
