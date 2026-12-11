"""Delta-engine types. Pure data: no ORM, no IO."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from core.models.appetite import AppetiteDraft, Cell
from core.models.shape import PageShape

if TYPE_CHECKING:  # a type only: core.enrichment imports this module
    from core.enrichment.legend_candidates import LegendCandidate


class HaltForReview(Exception):
    """Retirements plus replacements exceed the safety threshold. Store nothing (docs/04)."""

    def __init__(self, reason: str, proposed: dict[str, int]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.proposed = proposed


class DuplicateBytesError(Exception):
    """These exact bytes are already live under another source of the tenant (migration 0029). A
    refusal the operator can act on: it names the source to disable, never a raw unique violation."""

    def __init__(self, other_source: object) -> None:
        self.code = f"duplicate_bytes: already live under source {other_source}"
        super().__init__(self.code)


class RebaselineRefused(Exception):  # noqa: N818 - a refusal, recorded on the run, never retried
    """A re-baseline that is not one (ADR 0040): the bytes changed, the versions did not, the source
    waits for a review, or there is no document to re-read. `code` is recorded on the run."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ReEnrichRefused(Exception):  # noqa: N818 - a refusal, recorded on the run, never retried
    """A re-enrich or retry that is not one (ADR 0044): the bytes or the versions moved, the reading is
    not the ledger's, or the source waits for a review. `code` is recorded on the run."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class LiveChunk:
    chunk_id: UUID
    lineage_id: UUID
    chunk_hash: str
    slot_key: str
    revision: int
    pending_retire_count: int = 0
    first_absent_at: datetime | None = None
    absent_parser_version: str | None = None
    absent_normaliser_version: str | None = None


@dataclass(frozen=True)
class IncomingChunk:
    """A chunk produced by parsing, chunking and enrichment. Enrichment output is an INPUT here:
    Phase B has no model. A chunk whose enrichment failed arrives with `is_quarantined`."""

    chunk_hash: str
    slot_key: str
    stable_path: str
    display_path: str
    ordinal: int
    text: str
    token_count: int
    chunk_kind: str
    authority_type: str
    jurisdiction_mode: str | None = None
    jurisdictions: tuple[str, ...] = ()
    is_quarantined: bool = False
    quarantine_reason: str | None = None
    # what enrichment determined (docs/05). `provenance` is {field: {value, method, confidence,
    # evidence_span}}; page_start is the citation page (invariant 11).
    page_start: int | None = None
    effective_date: date | None = None
    effective_date_is_inferred: bool = False
    jurisdiction_expression: str | None = None
    jurisdiction_exclusions: tuple[str, ...] = ()
    mode_inherited: bool = False
    document_kind: str | None = None
    conditionality: bool | None = None
    provenance: dict[str, Any] = field(default_factory=dict)
    cells: tuple[Cell, ...] = ()  # a table row's cells, as the chunker read them
    appetite: tuple[AppetiteDraft, ...] = ()  # the rows made from those cells (core/enrichment)


@dataclass(frozen=True)
class Delta:
    to_embed: tuple[IncomingChunk, ...]  # new slot, new hash
    to_touch: tuple[tuple[LiveChunk, IncomingChunk], ...]  # same hash: move last_seen only
    replaced: tuple[tuple[LiveChunk, IncomingChunk], ...]  # same slot, different text
    absent: tuple[LiveChunk, ...]  # CANDIDATES for retirement, never an action

    @property
    def moved(self) -> tuple[tuple[LiveChunk, IncomingChunk], ...]:
        """The touched chunks the reading puts at another slot: moved in place, never superseded
        (ADR 0049). Part of `to_touch`, so a move changes no count and never counts to the halt."""
        return tuple((old, new) for old, new in self.to_touch if old.slot_key != new.slot_key)

    def counts(self) -> dict[str, int]:
        return {
            "to_embed": len(self.to_embed),
            "to_touch": len(self.to_touch),
            "replaced": len(self.replaced),
            "absent": len(self.absent),
        }


@dataclass(frozen=True)
class DeltaConfig:
    halt_fraction: float
    halt_min_live_chunks: int
    override_halt: bool = False  # a verified release run skips ONLY the halt check
    # A person released a vanish-halted re-baseline (ADR 0040 addendum): only that run sets it, and it
    # lifts the vanish check alone. Every other guard stays.
    vanish_released: bool = False


@dataclass(frozen=True)
class AbsenceDecision:
    action: str  # 'retire' | 'record' | 'wait'
    pending_retire_count: int = 0
    first_absent_at: datetime | None = None
    parser_version: str | None = None
    normaliser_version: str | None = None
    reasons: list[str] = field(default_factory=list)


AUTHORITY_RANK = {"agency_sop": 100, "carrier_to_agency": 50, "carrier_published": 10}


@dataclass(frozen=True)
class SourceRow:
    source_id: UUID
    tenant_id: str
    source_type: str
    carrier_id: UUID | None
    status: str
    reader_switched: bool = False  # a person switched it to the page reader (ADR 0057)

    @property
    def is_upload(self) -> bool:
        return self.source_type in ("upload", "email")


@dataclass(frozen=True)
class DocumentRow:
    document_id: UUID
    raw_hash: str
    content_hash: str
    revision: int
    row_count: int | None = None  # appetite rows its reading drafted; None: never recorded


@dataclass(frozen=True)
class Embedding:
    """What vector_store records for every vector: the model and OUR corpus generation."""

    model: str
    version: str


@dataclass(frozen=True)
class VectorInput:
    """A chunk's vector and its lexical text, both made before the transaction opened."""

    embedding: tuple[float, ...]
    lexical: str


@dataclass(frozen=True)
class IngestRequest:
    """One crawl or upload, fully prepared. Parsing, enrichment and embedding happened BEFORE
    the transaction opened; nothing in the apply step calls a model."""

    run_id: UUID
    source_id: UUID
    raw_hash: str
    content_hash: str
    chunks: tuple[IncomingChunk, ...]
    parser_version: str
    normaliser_version: str
    now: datetime
    not_modified: bool = False  # Gate 0: a 304 is positive evidence the document is unchanged
    etag: str | None = None
    last_modified: str | None = None
    # chunk_hash -> vector. A chunk that would go live without one is quarantined, so "live" always
    # means "has a vector" (docs/decisions/0022). Defaults are empty on purpose: forgetting them fails
    # closed instead of writing live chunks nobody can find.
    vectors: Mapping[str, VectorInput] = field(default_factory=dict)
    embedding: Embedding | None = None
    can_express_decline: bool | None = None  # computed from the legend; None is "not known"
    release_of: UUID | None = None  # the halted run this one releases; checked against the run row
    rebaseline: bool = False  # the same bytes re-read under a new version (ADR 0040)
    enrichment_version: str | None = None  # the enrichment code that enriched `chunks` (ADR 0044)
    shapes: tuple[PageShape, ...] = ()  # what each page's reader matched (ADR 0048)
    legend_entries: "tuple[LegendCandidate, ...]" = ()  # printed wordings, level NULL (ADR 0050)
    reader_version: str | None = None  # None: the page reader did not run (ADR 0052)
    reader_counts: Mapping[str, int] | None = None  # what it did; None exactly when the version is

    @property
    def row_count(self) -> int:
        """The appetite rows this reading drafted, before scope expansion."""
        return sum(len(c.appetite) for c in self.chunks)


@dataclass(frozen=True)
class IngestResult:
    outcome: str  # 'ok' | 'noop' | 'halted' | 'error'
    inserted: int = 0
    retired: int = 0
    touched: int = 0
    halt_reason: str | None = None


@dataclass(frozen=True)
class Versions:
    parser: str
    normaliser: str


@dataclass(frozen=True)
class AbsencePolicy:
    spacing: timedelta
    confirmations: int


@dataclass(frozen=True)
class NewChunk:
    """One ledger row to insert. `state`/`reason` are decided by the caller, never defaulted."""

    tenant_id: str
    source_id: UUID
    document_id: UUID
    chunk_id: UUID
    lineage_id: UUID
    revision: int
    chunk: IncomingChunk
    state: str
    reason: str | None
    versions: Versions
    now: datetime
    enrichment_version: str | None = None


@dataclass(frozen=True)
class RunResult:
    run_id: UUID
    source_id: UUID
    outcome: str
    versions: Versions
    halt_reason: str | None = None
    proposed_diff: dict[str, int] | None = None
    enrichment_version: str | None = None
    # what the run did (migration 0032): inserted, retired (rows that were live), leftovers superseded
    counts: tuple[int, int, int] = (0, 0, 0)
    reader_version: str | None = None  # migration 0044: compared like the parser version
    reader_counts: Mapping[str, int] | None = None


@dataclass(frozen=True)
class NewDocument:
    document_id: UUID
    tenant_id: str
    source_id: UUID
    raw_hash: str
    content_hash: str
    revision: int
    now: datetime
    can_express_decline: bool | None = None
    shapes: tuple[PageShape, ...] = ()
    row_count: int | None = None


SCOPES = frozenset({"expanded", "blocked_on_reference", "unknown"})


def initial_state(chunk: IncomingChunk, has_vector: bool) -> tuple[str, str | None]:
    """Invariant 6: a chunk that cannot be live is quarantined WITH a reason, never written with
    nulls. Level-2 content stays quarantined until a human confirms it (invariant 19). A chunk that
    would be live but has no vector is quarantined too: live means searchable."""
    if chunk.is_quarantined:
        return "quarantined", chunk.quarantine_reason or "enrichment_failed"
    if chunk.authority_type == "carrier_to_agency":
        return "quarantined", "awaiting_human_confirmation"
    if chunk.jurisdiction_mode is None:
        return "quarantined", "enrichment_missing"
    scope = (chunk.provenance.get("scope_resolution") or {}).get("value")
    if scope not in SCOPES:
        return "quarantined", "enrichment_missing: scope_resolution"
    if (scope == "expanded") != bool(chunk.jurisdictions):  # the database would refuse it (0021)
        return "quarantined", "enrichment_failed: scope_mismatch"
    if not has_vector:
        return "quarantined", "enrichment_missing: embedding"
    return "live", None


def will_be_live(chunk: IncomingChunk) -> bool:
    """True if the chunk would go live once it has a vector: the ones worth embedding."""
    return initial_state(chunk, True)[0] == "live"


@dataclass(frozen=True)
class ReEnrichRequest:
    """One re-enrich or retry, fully prepared: the stored bytes re-read and the chosen chunks enriched
    (and, for a retry, embedded) BEFORE the transaction opened (ADR 0044)."""

    run_id: UUID
    source_id: UUID
    mode: str  # 're_enrich' | 'enrich_retry'
    raw_hash: str
    chunks: tuple[IncomingChunk, ...]
    versions: Versions
    enrichment_version: str
    now: datetime
    lexical: Mapping[str, str] = field(default_factory=dict)  # chunk_hash -> lexical text
    vectors: Mapping[str, VectorInput] = field(default_factory=dict)  # a retry's new vectors
    embedding: Embedding | None = None
    release_of: UUID | None = None
    legend_entries: "tuple[LegendCandidate, ...]" = ()  # printed wordings, level NULL (ADR 0050)
    reader_version: str | None = None  # None: the page reader did not run (ADR 0052)
    reader_counts: Mapping[str, int] | None = None
