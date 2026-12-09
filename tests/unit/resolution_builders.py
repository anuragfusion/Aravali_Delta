"""In-memory statements for resolution tests. Ids are obviously fictitious (CLAUDE.md §8): never a
fixture, seed or corpus."""

from datetime import date

from core.models.appetite import Condition
from core.models.resolution import Statement, SubjectKey

KEY = SubjectKey(carrier_id="carrier-A", jurisdiction="US-TX", lob_code="GL", class_label="roofing")


def st(  # noqa: PLR0913
    sid: str = "s1",
    value: str = "target",
    *,
    level: str = "carrier_published",
    coverage: str = "state",
    jurisdiction: str | None = "US-TX",
    lob: str | None = "GL",
    class_label: str | None = "roofing",
    program: str | None = None,
    on: date | None = date(2026, 1, 1),
    precision: str = "day",
    inferred: bool = False,
    hedged: bool = False,
    confidence: float | None = None,
    method: str | None = None,
    axis: str = "appetite",
    carrier: str = "carrier-A",
    excluded: tuple[str, ...] = (),
    conditions: tuple[Condition, ...] = (),
    disclaimers: tuple[Condition, ...] = (),
    unresolved: tuple[Condition, ...] = (),
) -> Statement:
    return Statement(
        statement_id=sid,
        carrier_id=carrier,
        axis=axis,
        value=value,
        authority_type=level,
        coverage=coverage,
        jurisdiction=jurisdiction,
        lob_code=lob,
        class_label=class_label,
        program=program,
        effective_date=on,
        date_precision=precision,
        date_is_inferred=inferred,
        hedged=hedged,
        confidence=confidence,
        confidence_method=method,
        excluded=excluded,
        conditions=conditions,
        disclaimers=disclaimers,
        unresolved=unresolved,
    )
