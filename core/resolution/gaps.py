"""A gap needs two exact checks (docs/07): no applicable established row, and no live chunk whose
scope covers the key. Blocked or unknown scope is `scope_unresolved`, a different code."""

from collections.abc import Sequence

from core.models.resolution import ChunkScope, Gap, Statement, SubjectKey
from core.resolution.jurisdiction import applies


def _covers(c: ChunkScope, key: SubjectKey) -> bool:
    return c.coverage == "national" or (
        c.coverage == "state" and key.jurisdiction in c.jurisdictions
    )


def _scope_unknown(s: Statement, key: SubjectKey) -> bool:
    return (
        s.coverage == "unresolved"
        and s.carrier_id == key.carrier_id
        and s.lob_code in (None, key.lob_code)
    )


def find_gap(
    key: SubjectKey, stmts: Sequence[Statement], chunks: Sequence[ChunkScope]
) -> Gap | None:
    if any(applies(s, key) and s.value != "unknown" for s in stmts):
        return None  # not_applicable is an answer, never a gap
    if any(_covers(c, key) for c in chunks):
        return None  # prose may hold it: structured extraction covers table rows only
    if any(c.coverage == "unresolved" for c in chunks) or any(
        _scope_unknown(s, key) for s in stmts
    ):
        return Gap("scope_unresolved", key)
    return Gap("no_appetite_established", key)
