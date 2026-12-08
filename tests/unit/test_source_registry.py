"""The source list loader's reading of ops/global_sources_v2.csv. Fictitious URLs and carriers."""

import ast
from pathlib import Path

import pytest

from core.sources.registry import (
    SourceListError,
    missing_carriers,
    normalise_market,
    parse_sources,
)

ROOT = Path(__file__).resolve().parents[2]


def row(**kw: str) -> dict[str, str]:
    base = {
        "url": "https://carrier-a.example/guide.pdf",
        "carrier": "carrier-A",
        "program": "",
        "division": "",
        "source_type": "pdf",
        "market": "Admitted",
        "crawl_frequency": "weekly",
        "jurisdictions": "",
        "lob_hint": "",
        "notes": "",
        "status": "",
    }
    return base | kw


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("Admitted", ("admitted",)),
        ("E&S", ("surplus_lines",)),
        ("Admitted / E&S", ("admitted", "surplus_lines")),
        ("E&S / Admitted", ("admitted", "surplus_lines")),
        ("E&S (platform)", ("surplus_lines",)),
        ("Admitted (MGA)", ("admitted",)),
        ("", None),
    ],
)
def test_market_is_normalised_and_a_channel_is_not_a_market(raw: str, want: object) -> None:
    assert normalise_market(raw) == want


def test_an_unknown_market_is_refused_not_guessed() -> None:
    with pytest.raises(SourceListError, match="Lloyd"):
        normalise_market("Lloyd's")


def test_market_raw_keeps_what_the_csv_wrote() -> None:
    (s,) = parse_sources([row(market="E&S (platform)")])
    assert s.market == ("surplus_lines",) and s.market_raw == "E&S (platform)"


def test_empty_jurisdictions_and_notes_are_none_never_empty() -> None:
    (s,) = parse_sources([row()])
    assert s.jurisdictions_hint is None and s.lob_hint is None and s.source_note is None
    (t,) = parse_sources([row(jurisdictions="US-AL;US-MS", notes="2025")])
    assert t.jurisdictions_hint == ("US-AL", "US-MS") and t.source_note == "2025"


def test_a_fragment_is_stripped_and_two_rows_for_one_url_are_refused() -> None:
    (s,) = parse_sources([row(url="https://carrier-a.example/g.pdf#retry1")])
    assert s.url == "https://carrier-a.example/g.pdf"
    with pytest.raises(SourceListError, match="twice"):
        parse_sources([row(url="https://x.example/a.pdf"), row(url="https://x.example/a.pdf#p2")])


def test_a_parked_row_needs_no_carrier_and_any_other_row_does() -> None:
    (s,) = parse_sources([row(carrier="", status="parked")])
    assert s.is_parked and s.carrier is None
    with pytest.raises(SourceListError, match="no carrier"):
        parse_sources([row(carrier="")])


@pytest.mark.parametrize(
    "bad",
    [{"source_type": "docx"}, {"crawl_frequency": "hourly"}, {"status": "maybe"}, {"url": ""}],
)
def test_an_unreadable_row_is_refused(bad: dict[str, str]) -> None:
    with pytest.raises(SourceListError):
        parse_sources([row(**bad)])


def test_missing_carriers_lists_every_unknown_name() -> None:
    specs = parse_sources(
        [row(url="https://a.example/1", carrier="carrier-B"), row(url="https://a.example/2", carrier="carrier-C"),
         row(url="https://a.example/3", carrier="carrier-A"), row(url="https://a.example/4", carrier="", status="parked")]
    )  # fmt: skip
    assert missing_carriers(specs, {"carrier-A"}) == ["carrier-B", "carrier-C"]


HINTS = ("lob_hint", "jurisdictions_hint", "source_note", "market")
SCOPE_PACKAGES = ("core/enrichment", "core/resolution", "core/retrieval", "core/ontology")


def test_the_source_notes_are_never_read_by_scope_or_placement_code() -> None:
    """lob_hint, jurisdictions_hint and source_note are for a person; market is display only until
    surplus-lines rules are verified. No enrichment, resolution, retrieval or ontology code names them."""
    found = []
    for pkg in SCOPE_PACKAGES:
        for py in (ROOT / pkg).rglob("*.py"):
            words = set()
            for n in ast.walk(ast.parse(py.read_text())):
                if isinstance(n, ast.Name):
                    words.add(n.id)
                elif isinstance(n, ast.Attribute):
                    words.add(n.attr)
                elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                    words.update(n.value.replace(",", " ").split())  # SQL names a column as a word
            found += [f"{py.relative_to(ROOT)}: {h}" for h in HINTS if h in words]
    assert found == []
