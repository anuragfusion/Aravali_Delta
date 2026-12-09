"""ops/global_sources_v2.csv → what a GLOBAL source is. Pure: no IO beyond the rows given.

The CSV is the operator's list; this module refuses anything it cannot read rather than guessing.
`lob_hint`, `jurisdictions_hint` and `source_note` are notes for a person and leave here as notes:
a document's scope comes from the document (tests/unit/test_source_registry.py proves no scope
code reads them).
"""

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

# VERIFY: display only. Placement must not read `market` until surplus-lines rules in
# jurisdiction_line_rules are verified (docs/verify.md).
MARKETS = {"admitted": "admitted", "e&s": "surplus_lines"}
FORMATS = frozenset({"pdf", "html"})
FREQUENCIES = {"weekly": timedelta(days=7)}
PARKED = "parked"
DECLARABLE = "prose"  # the only shape a person may declare (ADR 0048); the rest are detected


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
    expected_shape: str | None = None  # a person's declaration, with who, what and when (ADR 0048)
    expected_shape_note: str | None = None
    expected_shape_by: str | None = None
    expected_shape_at: date | None = None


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


def _declaration(
    row: Mapping[str, str], url: str, declarers: Collection[str]
) -> tuple[str | None, str | None, str | None, date | None]:
    """Only 'prose', and then a note, a person and a date, all three. Only a named person declares
    (settings), never a model: with no list given, nobody does."""
    shape, note = _blank(row.get("expected_shape")), _blank(row.get("shape_note"))
    by, when = _blank(row.get("shape_by")), _blank(row.get("shape_date"))
    if shape is None:
        if note or by or when:
            raise SourceListError(f"{url}: shape_note/shape_by/shape_date but no expected_shape")
        return None, None, None, None
    if shape != DECLARABLE:
        raise SourceListError(f"{url}: only {DECLARABLE!r} can be declared, not {shape!r}")
    for name, value in (("shape_note", note), ("shape_by", by), ("shape_date", when)):
        if value is None:
            raise SourceListError(f"{url}: a declared shape needs {name} (who looked, what, when)")
    assert note and by and when
    if by not in declarers:
        raise SourceListError(f"{url}: shape_by must be a person who may declare, not {by!r}")
    try:
        day = date.fromisoformat(when)
    except ValueError:
        raise SourceListError(f"{url}: shape_date {when!r} is not YYYY-MM-DD") from None
    return shape, note, by, day


def _spec(row: Mapping[str, str], declarers: Collection[str]) -> SourceSpec:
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
    shape, shape_note, shape_by, shape_at = _declaration(row, url, declarers)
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
        expected_shape=shape,
        expected_shape_note=shape_note,
        expected_shape_by=shape_by,
        expected_shape_at=shape_at,
    )


def parse_sources(
    rows: Iterable[Mapping[str, str]], declarers: Collection[str] = ()
) -> list[SourceSpec]:
    specs = [_spec(r, declarers) for r in rows]
    twice = sorted(u for u, n in Counter(s.url for s in specs).items() if n > 1)
    if twice:
        raise SourceListError(f"the same URL twice (fragment ignored): {twice}")
    return specs


def missing_carriers(specs: Iterable[SourceSpec], known: Iterable[str]) -> list[str]:
    """Every carrier named in the list and absent from the database. Never created here."""
    return sorted({s.carrier for s in specs if s.carrier} - set(known))
