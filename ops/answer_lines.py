"""Test only: which lines of business a carrier has in the stored guides, counted in SQL.

Used when a question asks for a list (the lines of a carrier, the carriers of a line): the product's
verdict needs a business class, so it cannot answer those. A count is of stored entries, never proof a carrier writes."""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text

from core.db import plain_session
from core.db.repositories.appetite import AS_OF
from ops.answer_check import CONFIRMED, UNCONFIRMED, Checked, Claim, Source
from ops.query_ui import SVC

LEVELS = ("target", "acceptable", "restricted", "declined")
Entry = tuple[str, str, str, str, bool]  # carrier, line, business class, level, state confirmed


def count_lines(entries: Iterable[Entry], states: Sequence[str]) -> list[Source]:
    """Pure. One source per carrier and state status. A class listed at two levels (they differ by
    state) is one class in the total and counts once under each level."""
    groups: dict[tuple[str, bool], dict[str, set[tuple[str, str]]]] = {}
    for carrier, line, label, level, confirmed in entries:
        groups.setdefault((carrier, confirmed), {}).setdefault(line, set()).add((label, level))
    out: list[Source] = []
    for (carrier, confirmed), lines in sorted(groups.items(), key=lambda g: (g[0][0], not g[0][1])):
        rows = []
        for line, pairs in sorted(lines.items(), key=lambda x: (-len(x[1]), x[0])):
            n = Counter(level if level in LEVELS else "no clear level" for _, level in pairs)
            levels = ", ".join(f"{n[x]} {x}" for x in (*LEVELS, "no clear level") if n[x])
            rows.append(f"{line}: {len({label for label, _ in pairs})} business classes ({levels})")
        note = f"{CONFIRMED}: among {', '.join(states)}" if confirmed else UNCONFIRMED
        out.append(
            Source(
                f"L{len(out) + 1}", carrier, "SQL count of stored entries", note, "\n".join(rows)
            )
        )
    return out


def list_claims(sources: Sequence[Source]) -> list[Claim]:
    """Pure. The answer to a list question, one claim per counted row, written by code so none is lost."""
    return [
        Claim(text=f"{s.carrier} has entries for {row}", source=s.sid, quote=row)
        for s in sources
        if s.sid.startswith("L")
        for row in s.text.splitlines()
    ]


def with_verdicts(checked: Sequence[Checked], sources: Sequence[Source]) -> list[Checked]:
    """Pure. Every SQL verdict first, in its own words with its notes, so a model that says nothing
    cannot lose one. The model's retelling of a verdict is set aside: it could only repeat or bend it."""
    mine = [
        Checked(Claim(text=f"{s.carrier}: {s.text}", source=s.sid, quote=s.text), s, None, True)
        for s in sources
        if s.sid.startswith("V")
    ]
    told = "already stated from SQL"
    return mine + [
        replace(c, problem=told)
        if c.source and c.source.sid.startswith("V") and not c.problem
        else c
        for c in checked
    ]


async def fetch_lines(
    who: Sequence[UUID], lines: Sequence[str], states: Sequence[str], domestic: bool
) -> list[Source]:
    """Rows for the states asked, and (US states only: every guide here is a US one) rows whose guide
    names no state, kept apart as not confirmed."""
    async with plain_session(SVC) as ses:
        rows = await ses.execute(
            text(
                "SELECT DISTINCT k.name, l.name || ' (' || a.lob_code || ')', lower(btrim(a.class_label)),"
                " a.appetite, a.jurisdiction_code IS NOT NULL FROM appetite_rows a"
                " JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
                " JOIN carriers k ON k.carrier_id = a.carrier_id"
                " JOIN lines_of_business l ON l.lob_code = a.lob_code"
                " WHERE a.state = 'live' AND c.state = 'live' AND a.tenant_id = 'GLOBAL'"
                " AND a.class_label IS NOT NULL AND a.appetite <> 'not_applicable' "
                + AS_OF
                + "AND (:any_who OR a.carrier_id = ANY(CAST(:who AS uuid[])))"
                " AND (:any_line OR a.lob_code = ANY(CAST(:lines AS text[])))"
                " AND (a.jurisdiction_code = ANY(CAST(:states AS text[])) OR (:domestic"
                " AND a.jurisdiction_code IS NULL"
                " AND NOT COALESCE(a.jurisdiction_exclusions, '{}') && CAST(:states AS text[])))"
            ),
            {
                "any_who": not who, "who": list(who), "any_line": not lines, "lines": list(lines),
                "states": list(states), "domestic": domestic, "as_of": datetime.now(UTC).date(),
            },
        )  # fmt: skip
        return count_lines([(str(a), str(b), str(c), str(d), bool(e)) for a, b, c, d, e in rows], states)  # fmt: skip
