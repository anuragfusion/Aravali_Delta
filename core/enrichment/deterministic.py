"""Tiers 1 and 2 applied to one chunk. No model, no IO: the same text always gives the same chunk."""

from dataclasses import replace

from core.enrichment.jurisdictions import NOT_VERIFIED, Resolved, resolve
from core.enrichment.provenance import Prov, to_json
from core.enrichment.reference import Context, Reference
from core.enrichment.required import missing_fields
from core.enrichment.tier1_structural import structural
from core.enrichment.tier2_dictionary import find_class_codes, find_effective_date
from core.models.ingest import IncomingChunk


# VERIFY: only an unverified reference value is "blocked_on_reference" (docs/verify.md)
def scope_resolution(r: Resolved) -> str:
    """expanded: the array is filled. blocked_on_reference: empty ONLY because a reference value is
    NULL, so it can be run again the day it is verified: that list is the work queue. unknown: empty
    and nothing a reference value can change (varies, unstated, an unreadable exception, no line)."""
    if r.jurisdictions:
        return "expanded"
    return "blocked_on_reference" if r.note == NOT_VERIFIED else "unknown"


def _mode_prov(r: Resolved) -> dict[str, Prov]:
    """Mode and array are determined by rule, so confidence is 1.0 for the rule, not the reading:
    the span is what lets a person check it."""
    out = {"jurisdiction_mode": Prov(r.mode, "pattern", 1.0, r.evidence)}
    out["jurisdictions"] = Prov(list(r.jurisdictions), "pattern", 1.0, r.evidence)
    out["scope_resolution"] = Prov(scope_resolution(r), "pattern", 1.0, r.evidence)
    if r.inherited:  # say so, with where it came from: a person can check the title
        out["jurisdiction_inherited"] = Prov(True, "pattern", 1.0, r.evidence)
    if r.partial:  # the title covers part of the state: never confirmed (ADR 0043)
        out["jurisdiction_partial"] = Prov(r.partial, "pattern", 1.0, r.evidence)
    if r.note_mentions:  # kept for whoever reads the note's own line of business later
        out["jurisdiction_note_mentions"] = Prov(list(r.note_mentions), "pattern", 1.0, None)
    if r.note:
        out["jurisdiction_expansion"] = Prov(f"not expanded: {r.note}", "pattern", 1.0, r.evidence)
    return out


# VERIFY: a chunk that says nothing about states takes the document title's (docs/verify.md)
def _inherit(chunk: IncomingChunk, r: Resolved, ctx: Context) -> Resolved:
    """A chunk that says nothing about states takes the document title's. One that says anything (it
    varies, it refuses states, it names some, even only in a note) keeps its own statement. The title
    itself states the scope rather than inheriting it: a whole-state title reads its states from its own
    text; a partial one ("New York City") cannot, so it takes the scope it states, not inherited."""
    scope = ctx.document_scope
    silent = r.mode == "unknown" and not r.exclusions and not r.note_mentions
    if scope is None or not silent:
        return r
    return Resolved(
        "explicit_inclusion", scope.jurisdictions, evidence=scope.evidence,
        inherited=chunk.chunk_hash != scope.chunk_hash, partial=scope.partial,
    )  # fmt: skip


def enrich(chunk: IncomingChunk, ref: Reference, ctx: Context) -> IncomingChunk:
    """Fill what tiers 1 and 2 can determine. A chunk already quarantined stays as it is; a chunk
    still missing a required value is quarantined with the names of what is missing."""
    if chunk.is_quarantined:
        return chunk
    # ADR 0056 ruling R1: a model's reading never sets states, not even through its words' tagging;
    # it takes the guide's own scope (title, "all 50 states") or stays unknown (invariant 2)
    own = Resolved("unknown") if chunk.reader_version else resolve(chunk.text, ref, ctx)
    r = _inherit(chunk, own, ctx)
    prov = structural(chunk, ctx) | _mode_prov(r)
    if chunk.reader_version:
        prov["structure_reader"] = Prov(chunk.reader_version, "llm", 1.0)
    found = find_effective_date(chunk.text)
    inferred = found is None and ctx.document_date is not None
    when = found or ctx.document_date
    if when:
        prov["effective_date"] = Prov(
            when[0].isoformat(), "pattern", 1.0 if found else 0.6, when[1]
        )
    if codes := find_class_codes(chunk.text):
        prov["class_codes"] = Prov(codes, "pattern", 1.0)
    done = replace(
        chunk,
        jurisdictions=r.jurisdictions,
        jurisdiction_mode=r.mode,
        jurisdiction_expression=r.expression,
        jurisdiction_exclusions=r.exclusions,
        mode_inherited=r.inherited,
        effective_date=when[0] if when else None,
        effective_date_is_inferred=inferred,
        provenance=to_json(prov),
    )
    missing = missing_fields(done)
    if missing:
        return replace(
            done, is_quarantined=True, quarantine_reason=f"enrichment_failed: {', '.join(missing)}"
        )
    return done
