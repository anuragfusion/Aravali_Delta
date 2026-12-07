"""A gap needs two exact checks (docs/07): no applicable established row, and no live chunk whose
scope covers the key. Blocked or unknown scope is `scope_unresolved`, a different code."""

from collections.abc import Sequence

from core.models.resolution import ChunkScope, Gap, Statement, SubjectKey
from core.resolution.authority import FACT_LEVELS
from core.resolution.jurisdiction import applies, carve_outs, unqualified


def _reaches(c: ChunkScope, key: SubjectKey) -> bool:
    return c.coverage == "national" or (
        c.coverage == "state" and key.jurisdiction in c.jurisdictions
    )


# VERIFY: a covering chunk with no line tag is `scope_unresolved` until enrichment fills lob_codes (docs/verify.md).
def _chunk(c: ChunkScope, key: SubjectKey) -> str | None:
    """ "covers": it can hold this carrier's appetite for this line here. "unknown": it may, but its
    scope or line is not resolved, so neither a gap nor coverage can be claimed. None: not relevant.
    Another carrier's chunk, another line's, or the agency's own SOP prose never counts."""
    if c.carrier_id != key.carrier_id or c.authority_type not in FACT_LEVELS:
        return None
    if c.coverage == "unresolved":
        return "unknown"
    if not _reaches(c, key):
        return None
    if not c.lob_codes:
        return "unknown"
    if key.lob_code is None:  # no line named anywhere: a chunk tagged with any line may hold it
        return "covers"
    return "covers" if key.lob_code in c.lob_codes else None


def _scope_unknown(s: Statement, key: SubjectKey) -> bool:
    return (
        s.coverage == "unresolved"
        and s.carrier_id == key.carrier_id
        and s.lob_code in (None, key.lob_code)
    )


def find_gap(
    key: SubjectKey, stmts: Sequence[Statement], chunks: Sequence[ChunkScope]
) -> Gap | None:
    if (
        any(applies(s, key) and s.value != "unknown" for s in stmts)
        or carve_outs(stmts, key)
        or any(s.value != "unknown" for s in unqualified(stmts, key))
    ):
        return None  # not_applicable, a carve-out, a guide with no states: answers, never a gap
    verdicts = {_chunk(c, key) for c in chunks}
    if "covers" in verdicts:
        return None  # prose may hold it: structured extraction covers table rows only
    if "unknown" in verdicts or any(_scope_unknown(s, key) for s in stmts):
        return Gap("scope_unresolved", key, covering_chunks(key, chunks))
    return Gap("no_appetite_established", key)


def covering_chunks(key: SubjectKey, chunks: Sequence[ChunkScope]) -> tuple[str, ...]:
    """The chunks that cover or may cover this key: the evidence a gap or a lineless carrier cites."""
    return tuple(sorted(c.chunk_id for c in chunks if _chunk(c, key) in ("covers", "unknown")))
