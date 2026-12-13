"""PROTOTYPE (combined reading trial, plan 2026-12-13): the prompts and the JSON a model answers in when it
maps a page's structure by POINTING at LiteParse's runs (T1, T2 …) instead of copying text.

The reply is untrusted data (invariant 12): this module says what shape it may take; `structure_check`
decides what survives. The only free text a model may return is a place name, and that is kept only if
it is printed in the evidence runs (`core.enrichment.place_scope`)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROMPT_VERSION = "s5"  # s1: label columns read as value columns, sentences as headings; s2: one-run outline headings; s3: read with the o2 outline; s4: notices read as places, symbols copied as text
OUTLINE_VERSION = "o3"  # o1: a heading was one run; o2: row labels read as headings

DOC_KINDS = (
    "appetite_guide",
    "class_list",
    "underwriting_guidelines",
    "product_overview",
    "contact_sheet",
    "other",
)

OUTLINE_SYSTEM = (
    "You read the outline of one insurance carrier document from its text runs. Each run has an id "
    "(p<page>:T<n>), its height h in points, b if bold, and its text. Return JSON only, naming runs ONLY "
    "by their ids, never retyping text. document_kind: one of " + ", ".join(DOC_KINDS) + ". "
    "kind_evidence: the ids that show the kind (usually the title). title: the ids of the document's "
    "title. headings: every section heading in reading order with its level (1 = top) and ALL its "
    "runs (a heading printed as several runs or on two lines lists each of them): titles of sections, "
    "sub-sections, tables and lists; short titles, never a sentence of running text. Not a running "
    "header or footer repeated on every page, not a table's column headers or row labels, not a list "
    "item. Never "
    "invent an id. Use EXACTLY this shape: "
    '{"document_kind": "other", "kind_evidence": ["p1:T1"], "title": ["p1:T1"], '
    '"headings": [{"runs": ["p1:T2", "p1:T3"], "level": 1}]}'
)

PAGE_SYSTEM = (
    "You map the structure of one page of an insurance carrier's guide. You get the page image and its "
    "text runs: id (T1, T2 …), x,y of the run's top-left corner in points (origin top-left), height h, "
    "b if bold, then the text. Answer in JSON only, naming runs ONLY by their ids: never copy or "
    "retype text (place names are the one exception). Every id you use must be in the list. Use each "
    "T id at most once across headings, paragraphs, list items, table titles, headers, row labels and "
    "cells; places may reuse ids as evidence. "
    "headings: short section titles, never a sentence of running text. Headings the outline already "
    "found are given as H1, H2 …: refer to them by that id and never list them again. Add any other "
    "heading on this page as N1, N2 …, with its level (1 = top) and parent (the heading it sits under, "
    "or null). paragraphs: running text, its runs in reading order, with its parent heading. lists: "
    "stacked or bulleted lists; an item is the runs of ONE item (a wrapped item is several runs, one "
    "below the other). A list printed in two or more columns: never join runs from different columns "
    "into one item. "
    "tables: grids. The column or columns that NAME the rows (an industry, a class, a business type, a "
    "segment) are label columns: their headers go in label_headers (outermost first) and their text in "
    "each row's label and groups, never in columns or cells. columns: the VALUE columns only, left to "
    "right, each with its header runs (empty when it has no header of its own). A header printed on "
    "two or more lines lists all its runs, top to bottom, each directly under the one before; never "
    "pair runs that sit over different columns. rows: each with its label runs, its outer group labels "
    "(outermost first, each a list of runs; a group name printed once beside several rows belongs to "
    "each of them), and exactly as many cells as there are columns, in column order: count them. A "
    "cell lists the runs printed in it; if a symbol, icon, tick, cross, dot or colour is drawn in it, "
    "key is the id of the key entry it shows. A symbol printed as text in a cell (such as ■, ●, ✓ or "
    "✗) whose meaning the key gives is a mark too: set key to that entry and leave the symbol's run "
    "out of runs. A blank cell is {}. scale: when one header runs across "
    "several value columns as a scale (an arrow or gradient from one label to another), give the runs "
    "of the label at each end and the indexes (from 0, counting value columns only) of the first and "
    "last column it spans. key: the page's printed key for symbols or colours, entries {id: K1 …, "
    "label: runs of the printed meaning}. "
    "places: every statement about WHERE the carrier writes, does not write or limits this business, "
    "naming US states, Canadian provinces or part of one. Not a place: which company issues, "
    "underwrites or is licensed for the policies (a legal or licensing notice), an address or an "
    "office's location, a contact's region, a phone number. Names exactly as "
    'printed ("TX", "Texas"); effect: applies (written or available there), excluded (not written or '
    "not available there), restricted (only some of it, or with limits), refer (ask the underwriter "
    "first); scope: listed, all (every state) or all_except_listed; partial: the printed name of the "
    "smaller area when only part of a state is meant, else null; evidence: the runs where the names "
    "and the effect are printed; governs: the runs, or the heading id, of what it applies to. If you "
    "are unsure where a run belongs, leave it out. Never invent "
    "a run, a row, a column, a key entry or a place. Use EXACTLY this shape: "
    '{"headings": [{"id": "N1", "level": 2, "parent": "H1", "runs": ["T3"]}], '
    '"paragraphs": [{"parent": "N1", "runs": ["T4", "T5"]}], '
    '"lists": [{"parent": "N1", "items": [["T6"], ["T7", "T8"]]}], '
    '"tables": [{"parent": "H1", "title": ["T9"], "label_headers": [["T16"]], '
    '"columns": [{"header": ["T10", "T17"]}, {"header": []}], '
    '"rows": [{"label": ["T11"], "groups": [["T12"]], "cells": [{"runs": ["T13"]}, {"key": "K1"}]}], '
    '"scale": {"start": ["T10"], "end": ["T14"], "first": 0, "last": 1}}], '
    '"key": [{"id": "K1", "label": ["T15"]}], '
    '"places": [{"names": ["TX"], "effect": "restricted", "scope": "listed", "partial": null, '
    '"evidence": ["T7"], "governs": ["T7", "T8"]}]}'
)


class _Strict(BaseModel):
    """A field the shape does not name is dropped, never read: everything kept is checked in code."""

    model_config = ConfigDict(extra="ignore")


class OutlineHeading(_Strict):
    runs: list[str]  # "p3:T12", all on one page
    level: int = Field(ge=1, le=6)


class OutlineReading(_Strict):
    document_kind: Literal[DOC_KINDS] = "other"  # type: ignore[valid-type]
    kind_evidence: list[str] = Field(default_factory=list)
    title: list[str] = Field(default_factory=list)
    headings: list[OutlineHeading] = Field(default_factory=list)


class HeadingRead(_Strict):
    id: str
    level: int = Field(ge=1, le=6)
    parent: str | None = None
    runs: list[str]


class ParaRead(_Strict):
    parent: str | None = None
    runs: list[str]


class ListRead(_Strict):
    parent: str | None = None
    items: list[list[str]]


class CellRead(_Strict):
    runs: list[str] = Field(default_factory=list)
    key: str | None = None


class RowRead(_Strict):
    label: list[str]
    groups: list[list[str]] = Field(default_factory=list)
    cells: list[CellRead]


class ColumnRead(_Strict):
    header: list[str] = Field(default_factory=list)


class ScaleRead(_Strict):
    start: list[str]
    end: list[str]
    first: int = Field(ge=0)
    last: int = Field(ge=0)


class TableRead(_Strict):
    parent: str | None = None
    title: list[str] = Field(default_factory=list)
    label_headers: list[list[str]] = Field(default_factory=list)  # s2: headers of the label columns
    columns: list[ColumnRead]
    rows: list[RowRead]
    scale: ScaleRead | None = None


class KeyRead(_Strict):
    id: str
    label: list[str]


class PlaceRead(_Strict):
    names: list[str]
    effect: Literal["applies", "excluded", "restricted", "refer"]
    scope: Literal["listed", "all", "all_except_listed"] = "listed"
    partial: str | None = None
    evidence: list[str]
    governs: list[str] = Field(default_factory=list)


class PageStructure(_Strict):
    headings: list[HeadingRead] = Field(default_factory=list)
    paragraphs: list[ParaRead] = Field(default_factory=list)
    lists: list[ListRead] = Field(default_factory=list)
    tables: list[TableRead] = Field(default_factory=list)
    key: list[KeyRead] = Field(default_factory=list)
    places: list[PlaceRead] = Field(default_factory=list)
