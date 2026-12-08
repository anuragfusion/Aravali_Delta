"""The Hartford's 21 state appetite guides. Each names its states in its own title ("Appetite Guide -
MD, VA, WV"); enrichment must read them from the document's words and never be handed a list
(tests/golden/hartford_scope.json is an ORACLE, used only here, invariants 12 and 18)."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.pipeline import read_pdf
from core.enrichment.deterministic import enrich
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.reference import Context, Reference
from core.models.reference import Jur
from seeds.jurisdictions import jurisdiction_rows

pytestmark = pytest.mark.golden
HERE = Path(__file__).parent
SAMPLES = HERE.parent / "fixtures" / "samples"
MANIFEST = json.loads((HERE / "samples.json").read_text())
ORACLE = json.loads((HERE / "hartford_scope.json").read_text())["guides"]
REF = Reference(
    tuple(Jur(r["code"], r["country"], r["name"], r["kind"]) for r in jurisdiction_rows())
)
# What the owner's list says that the DOCUMENT does not: the guide's title is "MD, VA, WV" and the
# word DC appears nowhere in it. Not derived (a state is read from the text, not assumed).
NOT_IN_THE_DOCUMENT = {"state_appetite_guide_md_va_wv.pdf": {"US-DC"}}
# Two guides cover PART of New York ("New York City", "New York State (excludes NYC)"). A part of a state
# is not read as the state: nothing is claimed, and the gap is recorded (docs/verify.md).
PART_OF_A_STATE = {"state_appetite_guide_nyc.pdf", "state_appetite_guide_ny_excludes_nyc.pdf"}


def enriched(name: str):  # type: ignore[no-untyped-def]
    path = SAMPLES / "hartford" / name
    if not path.exists():
        pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == MANIFEST[f"hartford/{name}"]["sha256"]
    doc, a = read_pdf(data)
    cs = chunk_document(doc, a, ChunkConfig("carrier_published"), boilerplate(doc))
    ctx = Context(country="US", document_scope=find_doc_scope(cs, REF, Context(country="US")))
    return [enrich(c, REF, ctx) for c in cs]


@pytest.mark.parametrize("name", list(ORACLE))
def test_each_guide_names_the_states_the_owners_list_says_except_where_the_document_does_not(
    name: str,
) -> None:
    read = {
        j
        for c in enriched(name)
        if c.jurisdiction_mode == "explicit_inclusion"
        for j in c.jurisdictions
    }
    expected = set(ORACLE[name]["named_in_title"]) - NOT_IN_THE_DOCUMENT.get(name, set())
    if name in PART_OF_A_STATE:
        expected = {"US-NY"}  # the state, marked partial: never confirmed (ADR 0043)
    assert read == expected, f"{name}: read {sorted(read)}, expected {sorted(expected)}"


@pytest.mark.parametrize("name", ["state_appetite_guide_nv.pdf", "state_appetite_guide_az.pdf"])
def test_the_legal_footer_listing_other_states_is_not_read_as_coverage(name: str) -> None:
    """The footer says which Hartford company issues policies "In Arizona, California, New Hampshire,
    Texas, and Washington": that is not where this guide's classes are written."""
    chunks = enriched(name)
    footer = [c for c in chunks if "Certain coverages vary by state" in c.text]
    assert footer and all(
        c.jurisdiction_mode == "varies_unspecified" and not c.jurisdictions for c in footer
    )


@pytest.mark.parametrize("name", sorted(PART_OF_A_STATE))
def test_a_guide_for_part_of_new_york_claims_the_state_only_as_partial(name: str) -> None:
    """New York City only, or New York State excluding it: neither is all of New York. Owner ruling
    2026-12-08 (ADR 0043): scoped US-NY so a California question never sees it, but every scoped chunk
    is marked partial in the title's own words, so its rows are never `confirmed`. (Until that ruling
    this test asserted no state at all; the guides then answered every state, unconfirmed.)"""
    scoped = [c for c in enriched(name) if c.jurisdictions]
    assert scoped and all(c.jurisdictions == ("US-NY",) for c in scoped)
    inherited = [c for c in scoped if c.mode_inherited]
    assert inherited and all(c.provenance.get("jurisdiction_partial") for c in inherited)


@pytest.mark.parametrize("name", [n for n in ORACLE if n not in PART_OF_A_STATE])
def test_every_chunk_of_a_state_guide_carries_the_guides_states_and_says_where_they_came_from(
    name: str,
) -> None:
    """The class lists are the state-specific content: they inherit the title's states, marked as
    inherited and citing the title, so a state filter finds them. Only the footer, which says coverages
    "vary by state", keeps its own statement."""
    chunks = enriched(name)
    expected = tuple(
        sorted(set(ORACLE[name]["named_in_title"]) - NOT_IN_THE_DOCUMENT.get(name, set()))
    )
    own = [c for c in chunks if c.jurisdiction_mode == "varies_unspecified"]
    assert own and all("Certain coverages vary by state" in c.text for c in own)
    rest = [c for c in chunks if c.jurisdiction_mode != "varies_unspecified"]
    assert rest and all(tuple(sorted(c.jurisdictions)) == expected for c in rest)
    inherited = [c for c in rest if c.mode_inherited]
    assert len(inherited) == len(rest) - 1  # everything but the title, which states its own
    assert all(
        c.provenance["jurisdictions"]["evidence_span"].startswith("Small Business Appetite Guide")
        for c in inherited
    )
    assert all(c.provenance["scope_resolution"]["value"] == "expanded" for c in rest)


def test_the_chunks_of_every_guide_are_the_ones_approved() -> None:
    """The regression artifact: what the parser, chunker and enricher make of each guide (text, page,
    states, mode, inherited). The PDFs are not committed (third-party documents); this derived file is.
    A change shows up as a diff a person approves (GOLDEN_UPDATE=1 rewrites it)."""
    got = {
        name: [
            [c.page_start, c.jurisdiction_mode, sorted(c.jurisdictions), c.mode_inherited, c.text]
            for c in enriched(name)
        ]
        for name in ORACLE
    }
    path = HERE / "expected" / "hartford.json"
    if os.environ.get("GOLDEN_UPDATE") or not path.exists():
        path.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(path.read_text()) == got, "the parse changed. Review the diff and commit it."
