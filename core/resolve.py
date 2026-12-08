"""Composes the resolvers of core/resolution over one Bundle (docs/07): every carrier x state, per line
of business. Pure: the bundle is already assembled, nothing here reads a database or a model. A carrier
with no data is still in the answer, as a gap; nothing is filled in to look complete."""

from collections.abc import Sequence

from core.models.resolution import (
    Bands,
    Bundle,
    CarrierState,
    Discovery,
    Gap,
    SopContext,
    SubjectKey,
    norm_label,
)
from core.models.resolve import Resolution
from core.resolution.authority import resolve_fact
from core.resolution.fit import underwriting_fit
from core.resolution.gaps import covering_chunks, find_gap
from core.resolution.jurisdiction import within_reach
from core.resolution.multistate import resolve_multistate
from core.resolution.placement import placement_status
from core.resolution.sop import apply_sop


# VERIFY: no producer fills Profile, Bands or paper, so fit is `not_evaluable` and paper `unknown` (docs/verify.md).
def _one(b: Bundle, key: SubjectKey, ctx: SopContext) -> CarrierState:
    mine = [s for s in b.statements if s.carrier_id == key.carrier_id]
    own = within_reach(mine, key.jurisdiction, b.reach)
    fact = resolve_fact(key, own)
    return CarrierState(
        key.carrier_id,
        key.jurisdiction,
        fact,
        apply_sop(fact, key, b.sop_rules, ctx),
        placement_status(
            key.jurisdiction,
            key.lob_code
            or "",  # a line is always named here; the lineless case is a gap, not a state
            key.carrier_id,
            None,
            b.licences,
            b.appointments,
            ctx.today,
        ),
        underwriting_fit(None, Bands(), ()),
        find_gap(key, own, b.chunk_scopes),
    )


# VERIFY: with no line named, a chunk tagged with ANY line counts as covering (docs/verify.md).
def _lineless_gaps(b: Bundle, carriers: Sequence[str], class_label: str) -> tuple[Gap, ...]:
    keys = (
        SubjectKey(c, j, None, norm_label(class_label))
        for c in sorted(set(carriers))
        for j in b.jurisdictions
    )
    out = []
    for k in keys:
        # a carrier with matching evidence cannot disappear (docs/07): a covering chunk is no gap, but
        # with no line to resolve it is not an answer either, so it is listed as scope_unresolved
        if (g := find_gap(k, [], b.chunk_scopes)) is None and (
            cited := covering_chunks(k, b.chunk_scopes)
        ):
            g = Gap("scope_unresolved", k, cited)
        if g is not None:
            out.append(g)
    return tuple(out)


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
    if not b.jurisdictions:
        # Only the licensed set can be empty: requested states pass through unchanged and are never
        # cut by it (choose_jurisdictions; a state the agency is not licensed in is answered, and its
        # placement says licence not_recorded: invariant 13). Not a carrier gap: a configuration fact.
        return Resolution({}, "no_licensed_jurisdictions")
    if not carriers:
        # `no_carriers` claims discovery looked and found nobody: only a bundle that says so may.
        if b.discovery is Discovery.RAN_AND_EMPTY:
            return Resolution({}, "no_carriers")
        return Resolution({}, b.discovery_reason or "discovery_not_run")
    lines = sorted(set(lobs) or {s.lob_code for s in b.statements if s.lob_code})
    if not lines:  # asked, and nothing answered: a gap, found by the same two checks as any other
        return Resolution({}, None, None, _lineless_gaps(b, carriers, class_label))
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
