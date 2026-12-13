"""PROTOTYPE (combined reading trial, plan 2026-12-13): what survives the code checks of a model's pointing.

Everything here names LiteParse runs by id (T1 …), so the text that reaches a chunk is always the page's
own words. Headings carry a document-wide id: an outline heading is `H<n>`; a heading a page reader added
is `p<page>:N<n>`."""

from collections.abc import Mapping
from dataclasses import dataclass, field

Runs = tuple[str, ...]


@dataclass(frozen=True)
class Heading:
    id: str
    level: int
    parent: str | None
    page: int
    runs: Runs


@dataclass(frozen=True)
class Scale:
    """One header read as a scale across columns `first` … `last` (QBE's Target -> Restricted arrow)."""

    start: Runs
    end: Runs
    first: int
    last: int

    def step(self, column: int) -> tuple[int, int] | None:
        """(step, of) for a column inside the scale, counted from its start; None outside it."""
        if self.first <= column <= self.last:
            return column - self.first + 1, self.last - self.first + 1
        return None


@dataclass(frozen=True)
class Table:
    id: str
    parent: str | None
    title: Runs
    headers: tuple[Runs, ...]
    scale: Scale | None
    label_headers: tuple[Runs, ...] = ()


@dataclass(frozen=True)
class Cell:
    column: int
    runs: Runs
    key: Runs | None  # the printed label of the key entry whose mark is drawn here, if any


@dataclass(frozen=True)
class Item:
    """A paragraph, one list item or one table row, with the heading it sits under."""

    kind: str  # "paragraph" | "item" | "row"
    block: str  # what it belongs to: "P1" a paragraph, "L2" a list, "X1" a table
    parent: str | None
    runs: Runs  # the text; for a row, its label
    groups: tuple[Runs, ...] = ()
    cells: tuple[Cell, ...] = ()


@dataclass(frozen=True)
class Place:
    # as printed; kept only if printed in `evidence` (core.enrichment.place_scope)
    names: tuple[str, ...]
    effect: str  # applies | excluded | restricted | refer
    scope: str  # listed | all | all_except_listed
    partial: str | None  # the smaller area when only part of a state is meant ("Long Island")
    evidence: Runs
    governs: Runs  # run ids, or one heading id


@dataclass(frozen=True)
class Reject:
    what: str
    reason: str


@dataclass(frozen=True)
class Checked:
    page: int
    # headings this page's reader added (outline headings live in the Outline)
    headings: tuple[Heading, ...]
    tables: tuple[Table, ...]
    items: tuple[Item, ...]
    places: tuple[Place, ...]
    rejected: tuple[Reject, ...]
    unused: Runs
    # neighbour checks: kept, but a person should look (structure_context)
    flags: tuple[Reject, ...] = ()
    key: Mapping[str, Runs] = field(default_factory=dict)
    demoted: tuple[str, ...] = ()  # outline headings this page's reader read as content
