"""Conditions on a verdict (ADR 0043). Pure: no IO, no model.

A condition never decides anything: it is not part of agreement (two statements saying the same fact
are one answer whatever their conditions) and it is never a tie-breaker. It is shown. The one kind
that changes a verdict's qualification is `partial_jurisdiction`: a guide covering part of a state
speaks about that state but never confirms it.
"""

from collections.abc import Iterable

from core.models.resolution import FactCondition, Statement

PARTIAL = "partial_jurisdiction"
NAMES_NO_STATES = "guide_names_no_states"


def is_partial(s: Statement) -> bool:
    return any(c.kind == PARTIAL for c in s.conditions)


def fact_conditions(stmts: Iterable[Statement]) -> tuple[FactCondition, ...]:
    """Every condition of these statements, once each, with the statements carrying it, in the order
    first seen. A hidden condition makes a wrong placement; a shown one is only a question."""
    seen: dict[tuple[str, str], list[str]] = {}
    for s in stmts:
        for c in s.conditions:
            ids = seen.setdefault((c.kind, c.text), [])
            if s.statement_id not in ids:
                ids.append(s.statement_id)
    return tuple(FactCondition(k, t, tuple(ids)) for (k, t), ids in seen.items())


def unconfirmed_reason(stmts: Iterable[Statement]) -> str:
    """Why a verdict is `not_established` for this state: the state is named but the guide covers
    only part of it, or the guide names no state at all."""
    return PARTIAL if any(is_partial(s) for s in stmts) else NAMES_NO_STATES
