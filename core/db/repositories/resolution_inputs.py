"""The exact-key reads that build resolution's input bundle (docs/07). Never retrieval: a hard rule
or a fact is fetched by its key every time. Row-level security already limits every table to GLOBAL
plus the caller's own tenant, and the request role sees live facts only (0017)."""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.db.repositories.appetite import AS_OF, stored_conditions, stored_notes
from core.models.appetite import Condition
from core.models.resolution import (
    Appointment,
    ChunkScope,
    Licence,
    SopRule,
    Statement,
    norm_label,
)

_LIVE_WINDOW = "(effective_from IS NULL OR effective_from <= :on) AND (effective_to IS NULL OR effective_to >= :on)"


def _rows(result: Any) -> list[Any]:
    return [r._mapping for r in result]


def conditions_of(prov: Mapping[str, Any] | None) -> tuple[Condition, ...]:
    """A row's conditions (ADR 0043). `footnote` is how a footnote or footer was stored before
    `conditions` existed; a re-baseline keeps such rows when the chunk did not change, so it is read
    as a note."""
    p = prov or {}
    note = (Condition("note", p["footnote"]),) if p.get("footnote") else ()
    return note + tuple(Condition(c["kind"], c["text"]) for c in stored_conditions(p))


def disclaimers_of(prov: Mapping[str, Any] | None) -> tuple[Condition, ...]:
    """A row's document-wide notes (ADR 0046), apart from its conditions."""
    return tuple(Condition("document_disclaimer", t) for t in stored_notes(prov, "disclaimers"))


def unresolved_of(prov: Mapping[str, Any] | None) -> tuple[Condition, ...]:
    """A row's notes whose scope the document does not settle (ADR 0046)."""
    return tuple(
        Condition(n["kind"], n["text"], n.get("target_lob"))
        for n in stored_notes(prov, "unresolved_notes")
    )


async def fetch_statements(  # noqa: PLR0913
    session: AsyncSession,
    carriers: Sequence[UUID],
    jurisdictions: Sequence[str],
    lob: str | None,
    label: str | None,
    as_of: date,
) -> list[Statement]:
    """Live appetite rows for these carriers and states, and the rows whose scope is unresolved (they
    are returned so resolution can say `scope_unresolved`, never as a state). The class is matched as
    the guide prints it; a request with no class gets no class-level row. No line (`lob` None) is every line:
    resolution then answers each line on its own."""
    norm = norm_label(label) if label else None
    rows = await session.execute(
        text(
            "SELECT a.appetite_row_id, a.carrier_id, a.appetite, a.authority_type, a.jurisdiction_code, "
            "a.lob_code, a.class_label, a.program_id, a.effective_date, a.effective_date_is_inferred, "
            "a.confidence, a.jurisdiction_exclusions, a.source_chunk_id, a.provenance FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id "
            "WHERE a.carrier_id = ANY(CAST(:cars AS uuid[])) AND a.state = 'live' AND c.state = 'live' "
            "AND (CAST(:lob AS text) IS NULL OR a.lob_code = :lob) "
            "AND lower(regexp_replace(btrim(a.class_label), '\\s+', ' ', 'g')) = :label "
            "AND (a.jurisdiction_code IS NULL OR a.jurisdiction_code = ANY(CAST(:juris AS text[])) "
            "OR a.jurisdiction_exclusions && CAST(:juris AS text[])) "
            + AS_OF
            + "ORDER BY a.appetite_row_id"
        ),
        {
            "cars": list(carriers),
            "lob": lob,
            "label": norm,
            "juris": list(jurisdictions),
            "as_of": as_of,
        },
    )
    return [
        Statement(
            statement_id=str(r["appetite_row_id"]), carrier_id=str(r["carrier_id"]), axis="appetite",
            value=r["appetite"], authority_type=r["authority_type"],
            coverage="state" if r["jurisdiction_code"] else "unresolved",
            jurisdiction=r["jurisdiction_code"], lob_code=r["lob_code"],
            class_label=norm_label(str(r["class_label"])),
            program=str(r["program_id"]) if r["program_id"] else None,
            effective_date=r["effective_date"], date_is_inferred=r["effective_date_is_inferred"],
            confidence=float(r["confidence"]) if r["confidence"] is not None else None,
            excluded=tuple(r["jurisdiction_exclusions"] or ()),
            source_chunk_id=str(r["source_chunk_id"]), conditions=conditions_of(r["provenance"]),
            disclaimers=disclaimers_of(r["provenance"]), unresolved=unresolved_of(r["provenance"]),
        )
        for r in _rows(rows)
    ]  # fmt: skip


# VERIFY: the order that decides which carriers survive the cap; a tuning choice, not a domain rule (docs/verify.md).
_BEST_FIRST = (
    "CASE a.appetite WHEN 'target' THEN 0 WHEN 'acceptable' THEN 1 WHEN 'restricted' THEN 2 "
    "WHEN 'declined' THEN 4 ELSE 3 END"
)


async def fetch_carriers_for_class(
    session: AsyncSession, label: str, jurisdictions: Sequence[str], as_of: date, cap: int
) -> tuple[list[UUID], int]:
    """Carriers with a live appetite row for this class in these states: exact SQL on `appetite_rows`,
    never chunks (ADR 0010 G3). A row with no resolved scope or an exclusion naming the state matches
    too: resolution says `scope_unresolved` or `not_written` for it and must see the carrier. Cut at
    `cap` by best appetite then carrier id, so the same query always cuts the same carriers; the second
    value is how many matched, so a cut is never silent."""
    norm = norm_label(label)
    rows = await session.execute(
        text(
            f"SELECT a.carrier_id, MIN({_BEST_FIRST}) AS best, count(*) OVER () AS matched FROM ("
            "SELECT a.carrier_id, a.appetite FROM appetite_rows a JOIN chunk_ledger c "
            "ON c.chunk_id = a.source_chunk_id WHERE a.state = 'live' AND c.state = 'live' "
            "AND lower(regexp_replace(btrim(a.class_label), '\\s+', ' ', 'g')) = :label "
            "AND (a.jurisdiction_code IS NULL OR a.jurisdiction_code = ANY(CAST(:juris AS text[])) "
            "OR a.jurisdiction_exclusions && CAST(:juris AS text[])) " + AS_OF + ") a "
            "GROUP BY a.carrier_id ORDER BY best, a.carrier_id LIMIT :cap"
        ),
        {"label": norm, "juris": list(jurisdictions), "as_of": as_of, "cap": cap},
    )
    got = _rows(rows)
    return [r["carrier_id"] for r in got], (got[0]["matched"] if got else 0)


async def fetch_licensed_jurisdictions(session: AsyncSession, on: date) -> list[str]:
    rows = await session.execute(
        text(f"SELECT DISTINCT jurisdiction_code FROM tenant_jurisdictions WHERE {_LIVE_WINDOW}"),
        {"on": on},
    )
    return sorted(r[0] for r in rows)


async def fetch_licences(session: AsyncSession, jurisdictions: Sequence[str]) -> list[Licence]:
    rows = await session.execute(
        text(
            "SELECT jurisdiction_code, loa_codes, surplus_lines, effective_from, effective_to "
            "FROM tenant_jurisdictions WHERE jurisdiction_code = ANY(CAST(:j AS text[])) "
            "ORDER BY jurisdiction_code, licence_id"
        ),
        {"j": list(jurisdictions)},
    )
    return [Licence(r[0], tuple(r[1]) if r[1] else None, r[2], r[3], r[4]) for r in rows]


async def fetch_appointments(
    session: AsyncSession, carriers: Sequence[UUID], jurisdictions: Sequence[str]
) -> list[Appointment]:
    rows = await session.execute(
        text(
            "SELECT carrier_id, jurisdiction_code, appointment_type, effective_from, effective_to "
            "FROM tenant_carrier_appointments WHERE carrier_id = ANY(CAST(:c AS uuid[])) "
            "AND jurisdiction_code = ANY(CAST(:j AS text[])) ORDER BY carrier_id, jurisdiction_code, appointment_id"
        ),
        {"c": list(carriers), "j": list(jurisdictions)},
    )
    return [Appointment(str(r[0]), r[1], r[2], r[3], r[4]) for r in rows]


async def fetch_sop_rules(session: AsyncSession, carriers: Sequence[UUID]) -> list[SopRule]:
    """The tenant's own rules for these carriers or for every carrier. Which of them applies to a
    state, a line or a business unit is pure code in core/resolution/sop.py."""
    rows = await session.execute(
        text(
            "SELECT rule_id, sop_kind, directive, rule_text, reason, carrier_id, lob_codes, class_codes, "
            "jurisdictions, business_unit_id, priority, requires_disclosure, effective_from, "
            "effective_date_is_inferred, effective_to, review_by FROM sop_rules "
            "WHERE superseded_by IS NULL AND (carrier_id IS NULL OR carrier_id = ANY(CAST(:c AS uuid[]))) "
            "ORDER BY rule_id"
        ),
        {"c": list(carriers)},
    )
    return [
        SopRule(
            str(r["rule_id"]), r["sop_kind"], r["directive"], str(r["carrier_id"]) if r["carrier_id"] else None,
            tuple(r["lob_codes"]), tuple(r["class_codes"]), tuple(r["jurisdictions"]),
            str(r["business_unit_id"]) if r["business_unit_id"] else None, r["priority"],
            r["requires_disclosure"], r["effective_from"], r["effective_date_is_inferred"],
            r["effective_to"], r["review_by"], None, r["reason"], r["rule_text"],
        )
        for r in _rows(rows)
    ]  # fmt: skip


async def fetch_chunk_scopes(session: AsyncSession, carriers: Sequence[UUID]) -> list[ChunkScope]:
    """Where each live chunk of these carriers applies, from the index's metadata: the second exact
    check of a gap (docs/07). Scope, carrier, line and authority only, never text. The agency's own SOP
    prose is not appetite and is not fetched (invariant 19)."""
    rows = await session.execute(
        text(
            "SELECT DISTINCT ON (v.chunk_id) v.chunk_id, v.jurisdictions, v.scope_resolution, "
            "v.carrier_id, v.lob_codes, v.authority_type "
            "FROM vector_store v JOIN chunk_ledger c ON c.chunk_id = v.chunk_id "
            "WHERE v.carrier_id = ANY(CAST(:c AS uuid[])) AND v.chunk_state = 'live' AND c.state = 'live' "
            "AND v.authority_type <> 'agency_sop' ORDER BY v.chunk_id"
        ),
        {"c": list(carriers)},
    )
    return [
        ChunkScope(
            str(r[0]),
            "state" if r[2] == "expanded" and r[1] else "unresolved",
            tuple(r[1] or ()) if r[2] == "expanded" else (),
            str(r[3]) if r[3] else None,
            tuple(r[4] or ()),
            r[5],
        )
        for r in rows
    ]


REQUEST_ROLE = "aravali_api"


async def require_request_role(session: AsyncSession) -> None:
    """core/ does not leave its isolation to the caller: a service or ingest engine reads every
    tenant's licences and SOP rules, so resolution's inputs are read only as the request role."""
    role = await session.scalar(text("SELECT current_user"))
    if role != REQUEST_ROLE:
        raise PermissionError(f"the resolution bundle is assembled as {REQUEST_ROLE}, not {role}")


async def fetch_epochs(
    session: AsyncSession, tenant_id: str, carriers: Sequence[str], all_global: bool
) -> dict[str, int]:
    """The corpus epochs of the scopes a request read: structural GLOBAL, the tenant's own, each carrier
    read, and every GLOBAL carrier when the chunk search was not narrowed to named carriers (it could
    return any of them, so any republish must move the token)."""
    await require_request_role(session)
    keys = ["GLOBAL:*", tenant_id, *(f"GLOBAL:{c}" for c in carriers)]
    rows = await session.execute(
        text(
            "SELECT scope_key, epoch FROM corpus_epochs WHERE scope_key = ANY(CAST(:k AS text[])) "
            "OR (CAST(:g AS boolean) AND scope_key LIKE 'GLOBAL:%')"
        ),
        {"k": keys, "g": all_global},
    )
    return {r["scope_key"]: int(r["epoch"]) for r in _rows(rows)}
