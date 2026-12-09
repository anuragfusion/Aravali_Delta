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


# ---- a declaration is a record: only prose, with who looked, what they saw, and when (ADR 0048) ------

PEOPLE = frozenset({"anurag"})
DECLARED = {
    "expected_shape": "prose",
    "shape_note": "read p1-3: sentences, no table or list",
    "shape_by": "anurag",
    "shape_date": "2026-12-09",
}


def test_a_declared_prose_row_reads_all_four_parts() -> None:
    (spec,) = parse_sources([row(**DECLARED)], PEOPLE)
    assert (spec.expected_shape, spec.expected_shape_by) == ("prose", "anurag")
    assert spec.expected_shape_note == DECLARED["shape_note"]
    assert str(spec.expected_shape_at) == "2026-12-09"


def test_a_row_that_declares_nothing_carries_no_declaration() -> None:
    (spec,) = parse_sources([row()])
    assert spec.expected_shape is None and spec.expected_shape_note is None


@pytest.mark.parametrize("shape", ["class_list", "matrix", "none", "table"])
def test_only_prose_may_be_declared(shape: str) -> None:
    """Every other shape is detected, never declared: a declaration would hide a detection failure."""
    with pytest.raises(SourceListError, match="only 'prose'"):
        parse_sources([row(**DECLARED | {"expected_shape": shape})], PEOPLE)


@pytest.mark.parametrize("missing", ["shape_note", "shape_by", "shape_date"])
def test_a_declaration_needs_who_what_and_when(missing: str) -> None:
    with pytest.raises(SourceListError, match=missing):
        parse_sources([row(**DECLARED | {missing: ""})], PEOPLE)


def test_declaration_text_without_a_declared_shape_is_refused() -> None:
    with pytest.raises(SourceListError, match="no expected_shape"):
        parse_sources([row(shape_note="a stray note")], PEOPLE)


@pytest.mark.parametrize("who", ["assistant", "someone-else", "the reviewer"])
def test_a_declaration_by_someone_not_on_the_list_is_refused(who: str) -> None:
    with pytest.raises(SourceListError, match="person who may declare"):
        parse_sources([row(**DECLARED | {"shape_by": who})], PEOPLE)


def test_with_no_list_of_people_nobody_may_declare() -> None:
    """Fails closed: forgetting to pass the list refuses the declaration, it does not allow it."""
    with pytest.raises(SourceListError, match="person who may declare"):
        parse_sources([row(**DECLARED)])


def test_an_unreadable_declaration_date_is_refused() -> None:
    with pytest.raises(SourceListError, match="shape_date"):
        parse_sources([row(**DECLARED | {"shape_date": "last week"})], PEOPLE)
