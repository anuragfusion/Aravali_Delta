"""The structured path: "does X write Y in Z" answered from `appetite_rows`, no vector search (docs/06).

The route is code over RESOLVED inputs, never a model. Structured needs one carrier and a class as
that carrier prints it; `class_code` is NULL on every row until a crosswalk is verified, so free
text is never turned into a class here. Anything less is a semantic question.

Absence is a gap, not a decline: no row means "not established" and sends the question on to the
semantic path (invariant 17). A row that names no state never satisfies a state filter (invariant 2).
Appetite is not placement: every row says licence and appointment were not evaluated (invariant 13)
until Phase F computes them. Authority is not resolved here; rows carry theirs.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from core.db import tenant_session
from core.db.repositories import appetite
from core.models.context import GLOBAL, TenantContext
from core.models.search import NOT_EVALUATED, Filters


def route(filters: Filters, class_label: str | None) -> Literal["structured", "semantic"]:
    one_carrier = len(filters.carrier_ids) == 1
    return "structured" if one_carrier and class_label and class_label.strip() else "semantic"


@dataclass(frozen=True)
class StructuredQuery:
    carrier_id: UUID
    class_label: str
    jurisdictions: tuple[str, ...] = ()
    lob_code: str | None = None
    as_of: date | None = None  # default: today

    def __post_init__(self) -> None:
        Filters(jurisdictions=self.jurisdictions)  # a malformed state is refused, never a quiet gap


@dataclass(frozen=True)
class StructuredRow:
    class_label: str
    lob_code: str
    appetite: str
    jurisdiction_code: str | None
    scope: str  # "global" | "tenant"
    authority_type: str
    authority_rank: int
    confidence: float | None
    page_start: int | None
    source_chunk_id: UUID  # the citation: chunk, page and the document version it was last seen in
    document_id: UUID | None
    jurisdiction_mode: str
    scope_resolution: str
    jurisdiction_exclusions: tuple[str, ...]  # the states the guide carves out of this row
    # Invariant 13: licence and appointment are separate facts and have no default, so Phase F
    # cannot forget to set them. Until it computes them, a row says it never looked.
    licence_status: str
    appointment_status: str


@dataclass(frozen=True)
class StructuredAnswer:
    matched: tuple[StructuredRow, ...]  # rows that satisfy the question
    unscoped: tuple[StructuredRow, ...]  # rows for the class that name no state: never a match
    excluded: tuple[StructuredRow, ...]  # rows whose guide statement carves the asked state out

    @property
    def established(self) -> bool:
        """A row whose appetite is `unknown` is shown but answers nothing."""
        return any(r.appetite != "unknown" for r in self.matched)

    @property
    def needs_semantic(self) -> bool:
        return not self.established  # an exception is a statement to read, not an answer


def _row(d: dict[str, object]) -> StructuredRow:
    return StructuredRow(
        str(d["class_label"]), str(d["lob_code"]), str(d["appetite"]),
        d["jurisdiction_code"],  # type: ignore[arg-type]
        "global" if d["tenant_id"] == GLOBAL else "tenant",
        str(d["authority_type"]), int(d["authority_rank"]),  # type: ignore[call-overload]
        None if d["confidence"] is None else float(d["confidence"]),  # type: ignore[arg-type]
        d["page_start"],  # type: ignore[arg-type]
        d["source_chunk_id"],  # type: ignore[arg-type]
        d["document_id"],  # type: ignore[arg-type]
        str(d["jurisdiction_mode"]), str(d["scope_resolution"]),
        tuple(d["jurisdiction_exclusions"] or ()),  # type: ignore[arg-type]
        NOT_EVALUATED, NOT_EVALUATED,
    )  # fmt: skip


async def answer_structured(
    engine: AsyncEngine, ctx: TenantContext, q: StructuredQuery
) -> StructuredAnswer:
    async with tenant_session(engine, ctx) as session:
        raw = await appetite.fetch_structured(
            session, q.carrier_id, q.class_label, q.lob_code, q.as_of
        )
    rows = [_row(d) for d in raw]
    if not q.jurisdictions:
        return StructuredAnswer(tuple(rows), (), ())
    wanted = set(q.jurisdictions)
    carved = [r for r in rows if wanted & set(r.jurisdiction_exclusions)]
    once = {(r.source_chunk_id, r.lob_code, r.appetite): r for r in carved}  # one per statement
    matched = tuple(r for r in rows if r.jurisdiction_code in wanted)
    unscoped = tuple(r for r in rows if r.jurisdiction_code is None and r not in carved)
    return StructuredAnswer(matched, unscoped, tuple(once.values()))
