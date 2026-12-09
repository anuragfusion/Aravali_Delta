"""Typed inputs and outputs of core/resolution (docs/07). Pure data: no IO, no ORM.

`value` of a Statement is an appetite (target..declined, not_applicable, unknown) or a status
(active, restricted, withdrawn, not_filed, unknown), told apart by `axis`."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from core.models.appetite import Condition

Outcome = Literal["a", "b", "tie", "conflict"]


def norm_label(label: str) -> str:
    """The class as the store compares it: case and spacing do not make a different class."""
    return " ".join(label.lower().split())


@dataclass(frozen=True)
class SubjectKey:
    carrier_id: str
    jurisdiction: str
    lob_code: str | None  # None: the request named no line and no row names one
    class_label: str | None


@dataclass(frozen=True)
class Statement:
    """One fact-axis statement. `coverage` keeps "national" apart from "scope unknown": an
    `unresolved` statement never applies to a state (invariant 2)."""

    statement_id: str
    carrier_id: str
    axis: str  # appetite | status
    value: str
    authority_type: str  # carrier_to_agency | carrier_published; agency_sop is refused
    coverage: str  # state | national | unresolved
    jurisdiction: str | None
    lob_code: str | None
    class_label: str | None
    program: str | None = None
    effective_date: date | None = None
    date_precision: str = "day"  # day | month | year
    date_is_inferred: bool = False
    hedged: bool = False
    confidence: float | None = None
    confidence_method: str | None = None
    excluded: tuple[str, ...] = ()  # "all states except ...": the states the statement names as out
    source_chunk_id: str | None = None  # the citation: a verdict is never shown without its source
    conditions: tuple[
        Condition, ...
    ] = ()  # never part of agreement: the fact is the same (ADR 0043)
    # Apart from conditions, never mixed in (ADR 0046): a note every row of the document carries, and
    # a note whose scope the document does not settle. Neither is part of agreement either.
    disclaimers: tuple[Condition, ...] = ()
    unresolved: tuple[Condition, ...] = ()


@dataclass(frozen=True)
class FactCondition:
    """A condition on the verdict, and the statements that carry it."""

    kind: str
    text: str
    statement_ids: tuple[str, ...]
    target_lob: str | None = None  # an unresolved note: the line it is about


@dataclass(frozen=True)
class Comparison:
    outcome: Outcome  # "conflict": recency and specificity pick different winners
    step: str  # the step that decided, or "" for a tie


@dataclass(frozen=True)
class Loser:
    statement: Statement
    reason: str  # recency | specificity | restrictiveness | confidence | authority | no_information


@dataclass(frozen=True)
class LevelResult:
    winner: Statement | None
    tied: tuple[Statement, ...]  # unresolved: none of these beat the others
    losers: tuple[Loser, ...]
    flags: tuple[str, ...] = ()  # applicability_conflict: a data-quality signal
    agreeing: tuple[Statement, ...] = ()  # say what the winner says: one answer, each one cited


@dataclass(frozen=True)
class FactVerdict:
    state: str  # decided | unresolved | not_applicable | not_established
    winner: Statement | None
    losers: tuple[Loser, ...]
    tied: tuple[Statement, ...]
    flags: tuple[str, ...] = ()
    context: tuple[Statement, ...] = ()  # evidence that is no verdict: a decline's exception
    # confirmed: a statement for this state. not_established: the winner names no states (docs/07).
    # None: there is no verdict to qualify.
    jurisdiction_status: str | None = None
    agreeing: tuple[Statement, ...] = ()  # the same fact from other documents: cited, not a tie
    # with `not_established`: guide_names_no_states | partial_jurisdiction. None otherwise.
    jurisdiction_reason: str | None = None
    conditions: tuple[FactCondition, ...] = ()  # the winner's and the agreeing statements', united
    disclaimers: tuple[FactCondition, ...] = ()  # a document-wide note, once (ADR 0046)
    unresolved_notes: tuple[FactCondition, ...] = ()  # `ambiguous`: shown, never a condition


@dataclass(frozen=True)
class ChunkScope:
    """A live chunk found by exact metadata match: only where it applies, never its text."""

    chunk_id: str
    coverage: str  # state | national | unresolved
    jurisdictions: tuple[str, ...]
    carrier_id: str | None  # a chunk with no carrier cannot cover any carrier's key
    lob_codes: tuple[str, ...]  # empty: enrichment has not tagged the line (ADR 0029)
    authority_type: str  # agency_sop prose is never appetite (invariant 19)


@dataclass(frozen=True)
class Gap:
    code: str  # no_appetite_established | scope_unresolved
    key: SubjectKey
    evidence: tuple[str, ...] = ()  # chunks that may hold the answer: cited, never hidden


@dataclass(frozen=True)
class Licence:
    jurisdiction: str
    loa_codes: tuple[str, ...] | None
    surplus_lines: bool | None
    effective_from: (
        date | None
    )  # NULL is "no start date": valid from the beginning, not "no record"
    effective_to: date | None


@dataclass(frozen=True)
class Appointment:
    carrier_id: str
    jurisdiction: str | None
    appointment_type: str
    effective_from: (
        date | None
    )  # NULL is "no start date": valid from the beginning, not "no record"
    effective_to: date | None


@dataclass(frozen=True)
class Placement:
    """Three fields, never one: licence, appointment, line of authority (invariant 13).
    held | lapsed | not_held | not_recorded. A missing record is not_recorded, never not_held.
    `warnings` are `field:reason` (no_record, lapsed, not_held, vocabulary_missing): one value, and the
    reason says which kind of "we cannot say" it is."""

    licence: str
    appointment: str
    loa: str
    appointment_type: str | None
    paper: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Bands:
    revenue_min: Decimal | None = None
    revenue_max: Decimal | None = None
    tiv_min: Decimal | None = None
    tiv_max: Decimal | None = None


@dataclass(frozen=True)
class Predicate:
    kind: str
    operator: str
    value: Decimal
    units: str | None


@dataclass(frozen=True)
class Profile:
    facts: Mapping[str, Decimal | None]


@dataclass(frozen=True)
class Fit:
    status: str  # fits | outside | not_evaluable
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SopRule:
    """One `sop_rules` row (docs/02). A hard rule: it reaches resolution by exact SQL, never from
    retrieval. `rule_text` is the rule as written, `reason` what the producer is shown."""

    rule_id: str
    sop_kind: str
    directive: str  # prohibit | prefer | require | warn
    carrier_id: str | None = None
    lob_codes: tuple[str, ...] = ()
    class_codes: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    business_unit_id: str | None = None
    priority: int = 0
    requires_disclosure: bool = False
    effective_from: date | None = None
    effective_date_is_inferred: bool = False
    effective_to: date | None = None
    review_by: date | None = None
    superseded_by: str | None = None
    reason: str | None = None
    rule_text: str = ""


@dataclass(frozen=True)
class SopContext:
    today: date
    stale_months: int  # settings.sop_stale_months
    business_unit_id: str | None = None  # the asking user's unit


@dataclass(frozen=True)
class Notice:
    code: str  # commission_disclosure | sop_stale | binding_warning | compliance_warning | submission_checklist
    must_display: bool
    rule_id: str
    params: Mapping[str, object]


@dataclass(frozen=True)
class Recommendation:
    """The recommendation axis: should we submit. Rules only; the fact axis is separate."""

    verdict: str  # submit | do_not_submit | prefer | no_rule | unresolved
    rules: tuple[str, ...]
    reason: str
    notices: tuple[Notice, ...]
    context: tuple[str, ...]  # service_standard rule ids: context, not a filter


@dataclass(frozen=True)
class CarrierState:
    """Everything resolution decided for one carrier in one jurisdiction."""

    carrier_id: str
    jurisdiction: str
    fact: FactVerdict
    recommendation: Recommendation
    placement: Placement
    fit: Fit
    gap: Gap | None


@dataclass(frozen=True)
class MultiState:
    results: tuple[CarrierState, ...]
    matrix: Mapping[str, Mapping[str, str]]  # carrier -> state -> fact label
    writes_in: Mapping[str, tuple[str, ...]]  # CONFIRMED states only
    unconfirmed: Mapping[str, tuple[str, ...]]  # states answered only by a guide that names none
    states: tuple[str, ...]
    intersection: tuple[str, ...]  # carriers writing (or writing with conditions) in every state
    order: tuple[str, ...]  # the intersection first
    gaps: tuple[Gap, ...]
    conflicts: tuple[Mapping[str, str], ...]
    notices: tuple[Notice, ...]
    basis: str  # request | tenant_licensed_set


class Discovery(StrEnum):
    """Where a bundle's carriers came from. `no_carriers` may be said ONLY after RAN_AND_EMPTY: an
    empty carrier list is not evidence that discovery looked (owner ruling 2026-12-08)."""

    NAMED = "named"  # the request named them; discovery was not needed
    RAN_AND_FOUND = "ran_and_found"
    RAN_AND_EMPTY = "ran_and_empty"
    DID_NOT_RUN = "did_not_run"  # `discovery_reason` says why


@dataclass(frozen=True)
class Bundle:
    """What `core/assemble.py` hands to resolution (docs/07 input contract)."""

    jurisdictions: tuple[str, ...]
    basis: str
    statements: tuple[Statement, ...]
    sop_rules: tuple[SopRule, ...]
    licences: tuple[Licence, ...]
    appointments: tuple[Appointment, ...]
    chunk_scopes: tuple[ChunkScope, ...]
    carriers: tuple[str, ...] = ()  # asked for, or discovered from appetite_rows by exact SQL
    matched: int | None = None  # how many carriers matched when they were discovered; None: named
    # Where "all states" reaches: states, the district, provinces; never a territory (docs/05). A guide
    # naming no states answers, qualified, only here. Empty: it answers nowhere (fails safe).
    reach: frozenset[str] = frozenset()
    # The default is DID_NOT_RUN: a path that never says discovery ran can never claim it found nothing.
    discovery: Discovery = Discovery.DID_NOT_RUN
    discovery_reason: str | None = (
        None  # why it did not run (no_class_label, no_licensed_jurisdictions)
    )
