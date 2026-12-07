"""Composes the resolvers of core/resolution over one Bundle (docs/07): every carrier x state, per line
of business. Pure: the bundle is already assembled, nothing here reads a database or a model. A carrier
with no data is still in the answer, as a gap; nothing is filled in to look complete."""

from collections.abc import Sequence

from core.models.resolution import (
    Bands,
    Bundle,
    CarrierState,
    SopContext,
    SubjectKey,
    norm_label,
)
from core.models.resolve import Resolution
from core.resolution.authority import resolve_fact
from core.resolution.fit import underwriting_fit
from core.resolution.gaps import find_gap
from core.resolution.multistate import resolve_multistate
from core.resolution.placement import placement_status
from core.resolution.sop import apply_sop


# VERIFY: no producer fills Profile, Bands or paper, so fit is `not_evaluable` and paper `unknown` (docs/verify.md).
def _one(b: Bundle, key: SubjectKey, ctx: SopContext) -> CarrierState:
    own = [s for s in b.statements if s.carrier_id == key.carrier_id]
    fact = resolve_fact(key, own)
    return CarrierState(
        key.carrier_id,
        key.jurisdiction,
        fact,
        apply_sop(fact, key, b.sop_rules, ctx),
        placement_status(
            key.jurisdiction,
            key.lob_code,
            key.carrier_id,
            None,
            b.licences,
            b.appointments,
            ctx.today,
        ),
        underwriting_fit(None, Bands(), ()),
        find_gap(key, own, b.chunk_scopes),
    )


def resolve_all(
    b: Bundle,
    carriers: Sequence[str],
    lobs: Sequence[str],
    class_label: str | None,
    ctx: SopContext,
) -> Resolution:
    """`lobs` empty means the request named no line: resolve over the lines of the matching rows."""
    if class_label is None:
        return Resolution({}, "no_class_label")
    lines = sorted(set(lobs) or {s.lob_code for s in b.statements if s.lob_code})
    if not lines:
        return Resolution({}, "no_lob_rows")
    return Resolution(
        {
            lob: resolve_multistate(
                [
                    _one(b, SubjectKey(c, j, lob, norm_label(class_label)), ctx)
                    for c in sorted(set(carriers))
                    for j in b.jurisdictions
                ],
                b.basis,
            )
            for lob in lines
        }
    )
