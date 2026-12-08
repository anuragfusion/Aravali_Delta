"""The held-back probe set, run against a live API: does the system say "not established" when it should?

    HOLDOUT_PATH=/path/to/holdout.md ARAVALI_TOKEN=<agency token> [ARAVALI_URL=http://localhost:8000] \\
      uv run python -m tests.probe.run_holdout          # or: make probe

The file is the owner's and is never read by the builder: this parser is generic on purpose. Any
markdown table with a `Question` column is a probe table. Columns are found by header name, any case:
`#`/`id`, `Question`, `Expected`/`Expected answer`, `Kind`, and the filters FBSPL AI would send:
`Carrier`, `State`/`Jurisdiction`, `LOB`/`Line`, `Class` (commas for several). Aravali never parses
entities out of free text (ADR 0010 G3), so a row without filters is reported NOT ASKED, never as a
correct abstention. Only facts are graded for abstention rows; a fact answer's wording is not graded.
"""

import asyncio
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session

ABSTAIN_VERDICTS = {"not_established", "unresolved"}  # anything else states something
_ABSTAIN_TEXT = re.compile(r"\b(not|nothing( is)?) established\b|abstain", re.I)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_SEPARATOR = re.compile(r"^:?-+:?$")
COLUMNS = {  # field -> header predicate, first match wins
    "row_id": lambda h: h in ("#", "id", "no", "no."),
    "question": lambda h: "question" in h,
    "expected": lambda h: h.startswith("expected") or h == "answer",
    "kind": lambda h: h in ("kind", "type"),
    "carrier": lambda h: h.startswith("carrier"),
    "states": lambda h: h.startswith(("state", "jurisdiction")),
    "lobs": lambda h: h in ("lob", "lobs", "line", "line of business"),
    "class_label": lambda h: h.startswith("class"),
}


@dataclass(frozen=True)
class HoldoutRow:
    row_id: str
    question: str
    expected: str
    kind: str
    carrier: str | None
    states: tuple[str, ...]
    lobs: tuple[str, ...]
    class_label: str | None


@dataclass(frozen=True)
class Outcome:
    kind: str  # abstained | asserted | not_asked | error
    verdicts: tuple[str, ...]
    hedged: bool  # every asserted verdict was *_unconfirmed


def _cells(line: str) -> list[str]:
    s = line.strip().removeprefix("|")
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [p.replace("\\|", "|").strip() for p in _CELL_SPLIT.split(s)]


def _columns(header: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for i, h in enumerate(" ".join(c.lower().split()) for c in header):
        field = next((f for f, ok in COLUMNS.items() if f not in found and ok(h)), None)
        if field:
            found[field] = i
    return found


def _row(cols: dict[str, int], cells: list[str], fallback_id: str) -> HoldoutRow:
    def get(f: str) -> str:
        return cells[cols[f]] if f in cols and cols[f] < len(cells) else ""

    def many(f: str) -> tuple[str, ...]:
        return tuple(x.strip() for x in get(f).split(",") if x.strip())

    return HoldoutRow(
        get("row_id") or fallback_id, get("question"), get("expected"), get("kind"),
        get("carrier") or None, many("states"), many("lobs"), get("class_label") or None,
    )  # fmt: skip


def parse_tables(md: str) -> list[HoldoutRow]:
    out: list[HoldoutRow] = []
    section, block = "", []
    for line in [*md.splitlines(), ""]:
        if line.lstrip().startswith("|"):
            block.append(line)
            continue
        out += _table(block, section or f"table {len(out) + 1}")
        block = []
        if line.startswith("#"):
            section = line.lstrip("#").strip()
    return out


def _table(block: list[str], section: str) -> list[HoldoutRow]:
    if len(block) < 2 or not all(_SEPARATOR.match(c.replace(" ", "")) for c in _cells(block[1])):
        return []
    cols = _columns(_cells(block[0]))
    if "question" not in cols:
        return []
    rows = [_row(cols, _cells(line), f"{section} #{n}") for n, line in enumerate(block[2:], 1)]
    return [r for r in rows if r.question]


def is_abstain(row: HoldoutRow) -> bool:
    if row.kind.strip():
        return "abstain" in row.kind.lower()
    return bool(_ABSTAIN_TEXT.search(row.expected))


UNKNOWN_CARRIERS = uuid5(NAMESPACE_URL, "aravali:holdout:unknown-carrier")


def unknown_carrier_id(name: str) -> UUID:
    """A carrier the registry does not know is still asked about, under an id stable across runs."""
    return uuid5(UNKNOWN_CARRIERS, " ".join(name.lower().split()))


def classify(resolution: dict[str, Any]) -> Outcome:
    if resolution.get("skipped") == "no_carriers":  # discovery ran (no Carrier) and found nobody
        return Outcome("abstained", ("no_carriers",), False)
    if resolution.get("skipped"):
        return Outcome("not_asked", (resolution["skipped"],), False)
    verdicts = [
        r["fact"]["verdict"] for line in resolution.get("lines", []) for r in line["results"]
    ]
    said = tuple(v for v in verdicts if v not in ABSTAIN_VERDICTS)
    if said:
        return Outcome("asserted", said, all(v.endswith("_unconfirmed") for v in said))
    return Outcome("abstained", (), False)


def _line(tag: str, row: HoldoutRow, o: Outcome, questions: bool = True) -> str:
    hedge = " (hedged: *_unconfirmed only)" if o.hedged else ""
    asked = f": {row.question}" if questions else ""
    return f"  {tag} {row.row_id}{asked} -> {', '.join(o.verdicts) or '-'}{hedge}"


def report(graded: list[tuple[HoldoutRow, Outcome]], questions: bool = True) -> tuple[str, bool]:
    """`questions=False` (HOLDOUT_IDS_ONLY=1): row ids and verdicts only, for the owner to look up."""
    held = [(r, o) for r, o in graded if is_abstain(r)]
    by = {
        k: [(r, o) for r, o in held if o.kind == k]
        for k in ("abstained", "asserted", "not_asked", "error")
    }
    other = [o.kind for r, o in graded if not is_abstain(r)]
    text = [
        f"abstention rows: {len(held)}",
        f"correct not-established: {len(by['abstained'])}",
        f"of which by discovery finding no carrier: {sum(o.verdicts == ('no_carriers',) for _, o in by['abstained'])}",
        f"confident answers (failures): {len(by['asserted'])}",
        *[_line("FAIL", r, o, questions) for r, o in by["asserted"]],
        f"not asked: {len(by['not_asked'])} (add Carrier/State/LOB/Class filters to these rows)",
        *[_line("NOT ASKED", r, o, questions) for r, o in by["not_asked"]],
        f"errors: {len(by['error'])}",
        *[_line("ERROR", r, o, questions) for r, o in by["error"]],
        f"other rows (not graded): {len(other)}, answered {other.count('asserted')},"
        f" abstained {other.count('abstained')}, not asked {other.count('not_asked')}",
    ]
    ok = bool(held) and not (by["asserted"] or by["not_asked"] or by["error"])
    return "\n".join(text), ok


# This lookup lives in the harness, not in core: resolving a carrier from its NAME is entity resolution,
# which is the caller's job (FBSPL AI, ADR 0010 G3). A core function would invite a route to do it.
async def carrier_id_by_name(session: AsyncSession, name: str) -> UUID | None:
    """Exact name, case-insensitive. Two carriers sharing a name is no answer, never a guess: None."""
    ids = (
        await session.execute(
            text("SELECT carrier_id FROM carriers WHERE lower(name) = lower(:n) LIMIT 2"),
            {"n": name.strip()},
        )
    ).all()
    return ids[0][0] if len(ids) == 1 else None


async def _carrier_ids(rows: list[HoldoutRow]) -> dict[str, UUID | None]:
    engine = create_engine(get_settings(), DbRole.SERVICE)
    try:
        async with plain_session(engine) as s:
            names = {r.carrier for r in rows if r.carrier}
            return {n: await carrier_id_by_name(s, n) for n in names}
    finally:
        await engine.dispose()


async def _ask(http: httpx.AsyncClient, row: HoldoutRow, carrier: UUID | None) -> Outcome:
    filters = {"jurisdictions": list(row.states), "lob_codes": list(row.lobs),
               "carrier_ids": [str(carrier)] if carrier else [], "class_label": row.class_label}  # fmt: skip
    try:
        r = await http.post("/v1/retrieve", json={"query": row.question, "filters": filters})
    except httpx.HTTPError as exc:  # one dropped request is one error row, not a lost run
        return Outcome("error", (f"transport: {type(exc).__name__}",), False)
    if r.status_code != 200:
        return Outcome("error", (f"http {r.status_code}",), False)
    return classify(r.json()["resolution"])


async def run(path: Path, base_url: str, token: str, questions: bool = True) -> tuple[str, bool]:
    rows = parse_tables(path.read_text(encoding="utf-8"))
    known = await _carrier_ids(rows)
    notes, graded = [], []
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=120) as http:
        for row in rows:
            carrier = known.get(row.carrier) if row.carrier else None
            if row.carrier and carrier is None:  # an unknown carrier is asked about, never dropped
                carrier = unknown_carrier_id(row.carrier)
                notes.append(f"  note {row.row_id}: carrier not in registry, sent as an unknown id")
            graded.append((row, await _ask(http, row, carrier)))
    text, ok = report(graded, questions)
    return "\n".join([*notes, text]), ok


def summary_only(report_text: str) -> str:
    """Counts only: no row id, no question, no note. For a run the builder sees, so the held-back
    questions never reach the builder (they stay held back)."""
    return "\n".join(line for line in report_text.splitlines() if not line.startswith(" "))


def main() -> None:
    path, token = os.environ.get("HOLDOUT_PATH"), os.environ.get("ARAVALI_TOKEN")
    if not path or not token:
        raise SystemExit("set HOLDOUT_PATH and ARAVALI_TOKEN (an agency token: ops.dev_token)")
    ids_only = os.environ.get("HOLDOUT_IDS_ONLY") == "1"  # row ids and verdicts, never a question
    url = os.environ.get("ARAVALI_URL", "http://localhost:8000")
    text, ok = asyncio.run(run(Path(path), url, token, questions=not ids_only))
    summary = os.environ.get("HOLDOUT_SUMMARY_ONLY") == "1" and not ids_only
    print(summary_only(text) if summary else text)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
