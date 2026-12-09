"""The `resolution` object of docs/03, serialised from core/resolution's own words. Resolution decides
the verdicts; this module only names fields. One object for /v1/retrieve and for the appetite read."""

from typing import Any

from pydantic import BaseModel

from api.schemas.evidence import EvidenceOut
from core.models.resolution import CarrierState, Gap, MultiState, Notice, Statement
from core.models.resolve import Resolution
from core.resolution.multistate import fact_label
from core.retrieve_all import Evidence


def _ids(stmts: tuple[Statement, ...]) -> list[str]:
    return [s.statement_id for s in stmts]


class ConditionOut(BaseModel):
    kind: str  # note | restriction | partial_jurisdiction: where the condition came from (ADR 0043)
    text: str  # the document's own words
    statement_ids: list[str]


class UnresolvedNoteOut(ConditionOut):
    """A note whose scope the document does not settle (ADR 0046): `kind` is the reason, `target_lob`
    the line it is about when it names one. Shown, never a condition on the row."""

    target_lob: str | None


def _conditions(items: tuple[Any, ...]) -> list[ConditionOut]:
    return [
        ConditionOut(kind=c.kind, text=c.text, statement_ids=list(c.statement_ids)) for c in items
    ]


def _unresolved(items: tuple[Any, ...]) -> list[UnresolvedNoteOut]:
    return [
        UnresolvedNoteOut(kind=c.kind, text=c.text, statement_ids=list(c.statement_ids),
                          target_lob=c.target_lob)
        for c in items
    ]  # fmt: skip


class FactOut(BaseModel):
    verdict: str
    winner: str | None
    basis: list[str]
    reason: str
    flags: list[str]
    context: list[str]
    # `not_established`: the winning statement comes from a guide that names no states, so it is not
    # this state's answer. The qualifier is a field of the verdict, not a footnote (docs/07).
    jurisdiction_status: str | None
    jurisdiction_reason: str | None  # guide_names_no_states | partial_jurisdiction
    conditions: list[ConditionOut]  # shown, never decided on: a hidden one makes a wrong placement
    # Apart from conditions (ADR 0046): a note every row of the document carries, once; and a note
    # whose scope the document does not settle, with the reason. "We do not know" is shown, not hidden.
    document_disclaimers: list[ConditionOut]
    unresolved_notes: list[UnresolvedNoteOut]

    @classmethod
    def of(cls, s: CarrierState) -> "FactOut":
        f = s.fact
        lost = "; ".join(f"{x.statement.statement_id} lost on {x.reason}" for x in f.losers)
        tied = f"unresolved between {', '.join(_ids(f.tied))}" if f.tied else ""
        return cls(
            verdict="unresolved" if f.state == "unresolved" else fact_label(f),
            winner=f.winner.statement_id if f.winner else None,
            basis=_ids(f.tied)
            if f.tied
            else ([f.winner.statement_id, *_ids(f.agreeing)] if f.winner else []),
            reason="; ".join(x for x in (tied, lost) if x),
            flags=list(f.flags),
            context=_ids(f.context),
            jurisdiction_status=f.jurisdiction_status,
            jurisdiction_reason=f.jurisdiction_reason,
            conditions=_conditions(f.conditions),
            document_disclaimers=_conditions(f.disclaimers),
            unresolved_notes=_unresolved(f.unresolved_notes),
        )


class RecommendationOut(BaseModel):
    verdict: str
    rules: list[str]
    reason: str


class PlacementOut(BaseModel):
    licence: str
    appointment: str
    loa: str
    appointment_type: str | None
    paper: str
    warnings: list[str]


class FitOut(BaseModel):
    status: str
    reasons: list[str]


class ResultOut(BaseModel):
    jurisdiction: str
    carrier_id: str
    fact: FactOut
    recommendation: RecommendationOut
    placement: PlacementOut
    underwriting_fit: FitOut

    @classmethod
    def of(cls, s: CarrierState) -> "ResultOut":
        r, p = s.recommendation, s.placement
        return cls(
            jurisdiction=s.jurisdiction, carrier_id=s.carrier_id, fact=FactOut.of(s),
            recommendation=RecommendationOut(verdict=r.verdict, rules=list(r.rules), reason=r.reason),
            placement=PlacementOut(
                licence=p.licence, appointment=p.appointment, loa=p.loa,
                appointment_type=p.appointment_type, paper=p.paper, warnings=list(p.warnings),
            ),
            underwriting_fit=FitOut(status=s.fit.status, reasons=list(s.fit.reasons)),
        )  # fmt: skip


class GapOut(BaseModel):
    code: str
    jurisdiction: str
    carrier_id: str
    evidence: list[str]  # chunk ids that may hold the answer, cited in `citations`

    @classmethod
    def of(cls, g: Gap) -> "GapOut":
        return cls(
            code=g.code,
            jurisdiction=g.key.jurisdiction,
            carrier_id=g.key.carrier_id,
            evidence=list(g.evidence),
        )


class NoticeOut(BaseModel):
    code: str
    must_display: bool
    rule_id: str
    params: dict[str, Any]

    @classmethod
    def of(cls, n: Notice) -> "NoticeOut":
        return cls(
            code=n.code, must_display=n.must_display, rule_id=n.rule_id, params=dict(n.params)
        )


class LineOut(BaseModel):
    """One line of business: a line is never merged into another (an answer for GL says nothing of WC)."""

    lob_code: str
    results: list[ResultOut]
    matrix: dict[str, dict[str, str]]
    intersection: list[str]
    unconfirmed: dict[str, list[str]]  # carrier -> states answered only by a guide naming none
    order: list[str]
    conflicts: list[dict[str, str]]
    gaps: list[GapOut]
    notices: list[NoticeOut]

    @classmethod
    def of(cls, lob: str, m: MultiState) -> "LineOut":
        return cls(
            lob_code=lob, results=[ResultOut.of(s) for s in m.results],
            matrix={c: dict(v) for c, v in m.matrix.items()}, intersection=list(m.intersection),
            unconfirmed={c: list(v) for c, v in m.unconfirmed.items()},
            order=list(m.order), conflicts=[dict(c) for c in m.conflicts],
            gaps=[GapOut.of(g) for g in m.gaps],
            notices=[NoticeOut.of(n) for n in m.notices],
        )  # fmt: skip


class TruncatedOut(BaseModel):
    matched: int
    resolved: int


class ResolutionOut(BaseModel):
    jurisdiction_basis: str
    skipped: (
        str | None
    )  # no_class_label | no_licensed_jurisdictions | no_carriers: why nothing was resolved
    truncated: TruncatedOut | None  # carriers matched against carriers resolved; never silent
    lines: list[LineOut]
    gaps: list[GapOut]  # carrier-level: asked, nothing answered, no line to name
    citations: list[EvidenceOut]  # the source of every statement a verdict names

    @classmethod
    def of(cls, r: Resolution, basis: str, evidence: dict[str, Evidence]) -> "ResolutionOut":
        t = r.truncated
        return cls(
            jurisdiction_basis=basis, skipped=r.skipped,
            truncated=TruncatedOut(matched=t.matched, resolved=t.resolved) if t else None,
            lines=[LineOut.of(lob, m) for lob, m in sorted(r.by_lob.items())],
            gaps=[GapOut.of(g) for g in r.gaps],
            citations=[EvidenceOut.of(sid, e) for sid, e in sorted(evidence.items())],
        )  # fmt: skip
