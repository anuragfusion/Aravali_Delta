"""The types of the sections reader's output (moved out of sections_rows.py, ADR 0055 B5; re-exported
there, so every import of them from sections_rows keeps working). Data only: no check lives here.
"""

from dataclasses import dataclass

from core.chunking.sections_schema import Unsure
from core.config.settings import WrapGeometry
from core.models.appetite import AppetiteDraft
from core.models.blocks import Page
from core.models.ingest import IncomingChunk


@dataclass(frozen=True)
class Context:
    carrier: str | None
    lobs: tuple[
        str, ...
    ]  # the line(s) the owner names for the run; empty: no row without a section line
    page_text: str = (
        ""  # the page's reading-order text: page-local checks (a line); "" = chunk text
    )
    # every chunk of the page (sections_rows.page_context): with a quarantined one among them, a class
    # on no chunk may verify on the page text, placed (ADR 0055 B5); () = page verification is closed
    page_chunks: tuple[IncomingChunk, ...] = ()


@dataclass(frozen=True)
class SectionRow:
    draft: AppetiteDraft
    review_reason: str | None  # why the level is unknown (None: the table gave it)
    heading: str | None
    level_source: str | None = None  # status | heading | None: what decided the level
    lob_text: str | None = None  # the section's verified PRINTED line (text, never a code)
    lob_source: str | None = None  # "section" | "run" | None
    level_evidence: str | None = None  # the table row's evidence for the level (ADR 0054)
    verified_on: str | None = None  # "page_located": its class verified on page text (ADR 0055 B5)


@dataclass(frozen=True)
class SectionCondition:
    heading: str | None
    text: str


@dataclass(frozen=True)
class SectionRowCondition:
    class_label: str
    text: str
    heading: str | None


@dataclass(frozen=True)
class Unverified:
    kind: str  # class | condition | heading | status | row_condition | line_of_business
    text: str
    reason: str


@dataclass(frozen=True)
class SectionDrafts:
    rows: tuple[SectionRow, ...] = ()
    conditions: tuple[SectionCondition, ...] = ()
    unverified: tuple[Unverified, ...] = ()
    uncertain: tuple[Unsure, ...] = ()
    dropped_blank: int = 0
    needs_review: bool = True  # always: a label can be proved on the page, a level cannot
    wrapped: tuple[
        str, ...
    ] = ()  # "class:<label>" / "heading:<text>": verified only by the wrapped rule
    row_conditions: tuple[SectionRowCondition, ...] = ()
    headings: tuple[str, ...] = ()  # the verified headings of the page, for a later legend step
    lobs: tuple[str, ...] = ()  # the verified PRINTED lines of the page (text), dedup in order
    lob_named: int = 0  # sections whose printed line verified on the page
    lob_null: int = 0  # sections where the model gave no line
    # (label, verified printed status or None) for every class whose label stands on the chunk,
    # with or without a line: what a reader section chunk may print (ADR 0053)
    classes: tuple[tuple[str, str | None], ...] = ()
    page_located: tuple[str, ...] = ()  # class labels verified on the page text, placed (B5)

    def counts(self) -> dict[str, int]:
        kinds = [u.kind for u in self.unverified]
        return {
            "rows": len(self.rows),
            "classes_unverified": kinds.count("class"),
            "conditions_verified": len(self.conditions),
            "conditions_unverified": kinds.count("condition"),
            "headings_unverified": kinds.count("heading"),
            "uncertain": len(self.uncertain),
            "dropped_blank": self.dropped_blank,
            "statuses_unverified": kinds.count("status"),
            "row_conditions_verified": len(self.row_conditions),
            "row_conditions_unverified": kinds.count("row_condition"),
            "lob_named": self.lob_named,
            "lob_null": self.lob_null,
            "lob_unverified": kinds.count("line_of_business"),
        }


@dataclass(frozen=True)
class PageGeometry:
    page: Page
    row_tol: float | None  # None: unmeasured, so no status is ever in-row (fail closed)
    wrap: WrapGeometry | None = None  # None: a wrapped label is never proved by geometry
