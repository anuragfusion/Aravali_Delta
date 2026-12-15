"""Retrieval types: what is asked, and what comes back. Pure data."""

import re
from dataclasses import KW_ONLY, dataclass, field
from datetime import date
from typing import Literal, get_args
from uuid import UUID

# A chunk in one of these modes names no jurisdiction we can match: it can never satisfy a
# jurisdiction filter, whatever else about it fits (invariants 2 and 17).
JURISDICTION_BLIND_MODES = ("unknown", "varies_unspecified")
_JURISDICTION = re.compile(r"^[A-Z]{2}-[A-Z0-9]{2,3}$")
_CLASS_CODE = re.compile(r"^[A-Z]+:[0-9A-Za-z.]+$")
# ADR 0063: how a state request's chunks are ordered. "state": the state's matches, and the chunks of
# guides naming no states apart (ADR 0052). "topic": one list of both, ranked by relevance, each labelled.
Order = Literal["state", "topic"]
ORDERS: tuple[str, ...] = get_args(Order)


@dataclass(frozen=True)
class Filters:
    """RESOLVED filters: codes, never free text. Empty means "no restriction on this axis"."""

    jurisdictions: tuple[str, ...] = ()
    carrier_ids: tuple[UUID, ...] = ()
    class_codes: tuple[str, ...] = ()  # "NAICS:238160": the system is always present
    # ADR 0059: ONLY chunks of unknown state, from GLOBAL guides of carriers in these countries
    blind_countries: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        bad = [j for j in self.jurisdictions if not _JURISDICTION.match(j)]
        bad += [c for c in self.class_codes if not _CLASS_CODE.match(c)]
        if bad:
            raise ValueError(f"unresolved filter values: {bad}")
        if self.jurisdictions and self.blind_countries:
            raise ValueError("a filter is for confirmed states or for unknown ones, never both")


NOT_EVALUATED = "not_evaluated"  # invariant 13: licence and appointment were never looked at


@dataclass(frozen=True)
class SearchRequest:
    query: str
    filters: Filters = field(default_factory=Filters)
    k: int = 8
    include_global: bool = True
    # Merge (2026-12-29): the two unknown-state searches are keyword-only, so no caller binds one by
    # position to the other.
    _: KW_ONLY
    unconfirmed: Filters | None = None  # a second, separate search (ADR 0059)
    # ADR 0052: with a jurisdiction filter, also return the chunks whose guide names no states, apart
    # (`SearchResult.unstated`). The caller decides it is within the reach of "all states".
    with_unstated: bool = False
    order: Order = "state"  # ADR 0063: "topic" ranks both in one list; only with `with_unstated`

    def __post_init__(self) -> None:
        if self.k < 1:
            raise ValueError(f"k must be at least 1, got {self.k}")
        if self.unconfirmed and not self.unconfirmed.blind_countries:
            raise ValueError("the unconfirmed search needs a country: without one it is all states")
        if self.order not in ORDERS:
            raise ValueError(f"order must be one of {ORDERS}, got {self.order!r}")


@dataclass(frozen=True)
class Hit:
    """A retrieved chunk with its citation (invariant 11): source, page and document version."""

    chunk_id: UUID
    scope: str  # "global" | "tenant"
    score: float  # reciprocal-rank-fusion score within its scope
    dense_rank: int | None
    lexical_rank: int | None
    text: str
    display_path: str
    source_id: UUID
    document_id: UUID  # the document version this chunk was last seen in
    page_start: int | None
    authority_type: str
    authority_rank: int
    jurisdiction_mode: str
    jurisdictions: tuple[str, ...]
    licence_status: str  # no default: Phase F sets both, and cannot forget
    appointment_status: str
    effective_date: date | None = None  # of the document: 2018 or 2026 is the producer's to see
    effective_date_is_inferred: bool = False
    carrier_id: UUID | None = (
        None  # the source's carrier: tells a chunk whether its carrier was placed
    )
    jurisdiction_exclusions: tuple[str, ...] = ()  # states its own text names as exceptions
    # ADR 0055: how it meets the asked states (core/retrieval/scope_label.py); None when none was asked
    jurisdiction_match: str | None = None


@dataclass(frozen=True)
class SearchResult:
    hits: tuple[Hit, ...]
    timings_ms: dict[str, float]
    unconfirmed: tuple[Hit, ...] = ()  # never merged into `hits`: their state is unknown
    # ADR 0052: chunks of the filtered carriers whose jurisdiction is unstated. Never a match for the
    # requested jurisdictions (invariant 2) and never read by resolution: context, not confirmed.
    unstated: tuple[Hit, ...] = ()
