"""ops/global_sources_v2.csv → what a GLOBAL source is. Pure: no IO beyond the rows given.

The CSV is the operator's list; this module refuses anything it cannot read rather than guessing.
`lob_hint`, `jurisdictions_hint` and `source_note` are notes for a person and leave here as notes:
a document's scope comes from the document (tests/unit/test_source_registry.py proves no scope
code reads them).
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta

# VERIFY: display only. Placement must not read `market` until surplus-lines rules in
# jurisdiction_line_rules are verified (docs/verify.md).
MARKETS = {"admitted": "admitted", "e&s": "surplus_lines"}
FORMATS = frozenset({"pdf", "html"})
FREQUENCIES = {"weekly": timedelta(days=7)}
PARKED = "parked"


class SourceListError(ValueError):
    """The CSV says something the loader will not guess about. Nothing is written."""


@dataclass(frozen=True)
class SourceSpec:
    url: str  # without its fragment: a fragment never reaches the server (migration 0029)
    carrier: str | None
    program: str | None
    division: str | None
    expected_format: str
    crawl_frequency: timedelta
    market: tuple[str, ...] | None
    market_raw: str | None
    lob_hint: str | None
    jurisdictions_hint: tuple[str, ...] | None
    source_note: str | None
    is_parked: bool


def _blank(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def normalise_market(raw: str | None) -> tuple[str, ...] | None:
    """'Admitted / E&S' → ('admitted', 'surplus_lines'). A parenthetical is a channel ('(MGA)',
    '(platform)'), not a market: it stays in market_raw only."""
    if _blank(raw) is None:
        return None
    out = set()
    for token in str(raw).split("/"):
        key = re.sub(r"\(.*?\)", "", token).strip().casefold()
        if key not in MARKETS:
            raise SourceListError(f"unknown market {token.strip()!r} in {raw!r}")
        out.add(MARKETS[key])
    return tuple(sorted(out))


def _spec(row: Mapping[str, str]) -> SourceSpec:
    url = (row.get("url") or "").strip().split("#", 1)[0]
    fmt, freq = (row.get("source_type") or "").strip(), (row.get("crawl_frequency") or "").strip()
    status = _blank(row.get("status"))
    if not url or fmt not in FORMATS or freq not in FREQUENCIES or status not in (None, PARKED):
        raise SourceListError(
            f"unreadable row: url={url!r} format={fmt!r} freq={freq!r} status={status!r}"
        )
    carrier = _blank(row.get("carrier"))
    if carrier is None and status != PARKED:
        raise SourceListError(f"{url}: no carrier and not parked")
    jur = [j.strip() for j in (row.get("jurisdictions") or "").split(";") if j.strip()]
    return SourceSpec(
        url=url,
        carrier=carrier,
        program=_blank(row.get("program")),
        division=_blank(row.get("division")),
        expected_format=fmt,
        crawl_frequency=FREQUENCIES[freq],
        market=normalise_market(row.get("market")),
        market_raw=_blank(row.get("market")),
        lob_hint=_blank(row.get("lob_hint")),
        jurisdictions_hint=tuple(jur) or None,
        source_note=_blank(row.get("notes")),
        is_parked=status == PARKED,
    )


def parse_sources(rows: Iterable[Mapping[str, str]]) -> list[SourceSpec]:
    specs = [_spec(r) for r in rows]
    twice = sorted(u for u, n in Counter(s.url for s in specs).items() if n > 1)
    if twice:
        raise SourceListError(f"the same URL twice (fragment ignored): {twice}")
    return specs


def missing_carriers(specs: Iterable[SourceSpec], known: Iterable[str]) -> list[str]:
    """Every carrier named in the list and absent from the database. Never created here."""
    return sorted({s.carrier for s in specs if s.carrier} - set(known))
