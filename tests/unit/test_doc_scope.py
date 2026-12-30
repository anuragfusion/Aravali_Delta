"""A guide that names its states in its title applies them to the whole document (Hartford's state
guides). Narrow on purpose: one clear title, and a chunk with its own statement keeps it."""

import pytest

from core.enrichment.deterministic import enrich
from core.enrichment.doc_scope import find_doc_scope
from core.enrichment.reference import Context, Reference
from core.models.ingest import IncomingChunk
from tests.unit.test_jurisdictions import JURS

pytestmark = pytest.mark.unit
REF, US = Reference(JURS), Context(country="US")
TITLE = "Small Business Appetite Guide - Arizona"


def chunk(text: str, page: int = 1, **over: object) -> IncomingChunk:
    base = dict(
        chunk_hash=f"h-{abs(hash(text)) % 10**8}", slot_key=text[:20], stable_path="Doc", display_path="Doc",
        ordinal=0, text=text, token_count=5, chunk_kind="prose", authority_type="carrier_published",
        page_start=page,
    )  # fmt: skip
    return IncomingChunk(**(base | over))  # type: ignore[arg-type]


def run(*chunks: IncomingChunk) -> list[IncomingChunk]:
    scope = find_doc_scope(list(chunks), REF, US)
    ctx = Context(country="US", document_scope=scope)
    return [enrich(c, REF, ctx) for c in chunks]


def test_every_chunk_without_a_statement_of_its_own_inherits_the_title_states() -> None:
    title, classes = run(chunk(TITLE), chunk("Beauty Shops, Churches and Florists are written.", 2))
    assert classes.jurisdictions == ("US-AZ",) and classes.jurisdiction_mode == "explicit_inclusion"
    assert classes.mode_inherited is True and not title.mode_inherited  # the title states its own
    assert classes.provenance["scope_resolution"]["value"] == "expanded"
    assert classes.provenance["jurisdictions"]["evidence_span"] == TITLE  # the guide's own words


def test_a_chunk_that_states_something_about_states_keeps_its_own_statement() -> None:
    varies = chunk("Certain coverages vary by state and may not be available to all businesses.", 2)
    refuses = chunk("Not available in Florida or Texas.", 2)
    named = chunk("Also written in Oregon.", 2)
    out = {c.text: c for c in run(chunk(TITLE), varies, refuses, named)}
    assert (
        out[varies.text].jurisdiction_mode == "varies_unspecified"
        and not out[varies.text].mode_inherited
    )
    assert out[refuses.text].jurisdictions == () and not out[refuses.text].mode_inherited
    assert out[named.text].jurisdictions == ("US-OR",) and not out[named.text].mode_inherited


def test_a_chunk_whose_states_appear_only_in_a_note_does_not_inherit() -> None:
    noted = chunk("Roofing - GL: Preferred. Row note: WC available: AZ and NV only", 2)
    assert run(chunk(TITLE), noted)[1].mode_inherited is False


def test_several_states_in_one_title_are_all_inherited() -> None:
    out = run(chunk("Small Business Appetite Guide - MD, VA, WV"), chunk("A class list.", 2))
    assert out[1].jurisdictions == ("US-MD", "US-VA", "US-WV")


def test_a_document_with_no_title_scope_inherits_nothing() -> None:
    """The general guides name no states in a title: nothing may be assumed for them."""
    out = run(chunk("2024 Small Business Appetite Guide"), chunk("Roofing: Preferred.", 1))
    assert find_doc_scope([chunk("2024 Small Business Appetite Guide")], REF, US) is None
    assert all(c.jurisdiction_mode == "unknown" and not c.mode_inherited for c in out)


def test_two_titles_that_disagree_are_ambiguous_so_nothing_is_inherited() -> None:
    chunks = [
        chunk(TITLE),
        chunk("Small Business Appetite Guide - Texas"),
        chunk("A class list.", 2),
    ]
    assert find_doc_scope(chunks, REF, US) is None


def test_only_a_short_chunk_on_the_first_page_can_be_the_title() -> None:
    long_page_one = chunk("Appetite Guide - Arizona. " + "We write many classes of business. " * 10)
    on_page_two = chunk(TITLE, page=2)
    assert find_doc_scope([long_page_one], REF, US) is None
    assert find_doc_scope([on_page_two, chunk("cover", 1)], REF, US) is None


@pytest.mark.parametrize(
    ("title", "part"),
    [
        ("Appetite Guide - New York City", "New York City"),
        ("Appetite Guide - New York State (excludes NYC)", "New York State (excludes NYC)"),
    ],
)
def test_a_title_for_part_of_a_state_never_gives_the_whole_state(title: str, part: str) -> None:
    """Owner ruling 2026-12-08 (ADR 0043): the state, marked partial in the title's own words, so it is
    never `confirmed`. Before it, such a title gave no scope and the guide answered every state."""
    scope = find_doc_scope([chunk(title), chunk("A class list.", 2)], REF, US)
    assert scope is not None and scope.jurisdictions == ("US-NY",) and scope.partial == part


def test_a_chunk_under_a_partial_title_inherits_the_state_and_the_partial() -> None:
    title = "Small Business Appetite Guide - New York State (excludes NYC)"
    _, classes = run(chunk(title), chunk("Beauty Shops, Churches and Florists are written.", 2))
    assert classes.jurisdictions == ("US-NY",) and classes.jurisdiction_mode == "explicit_inclusion"
    assert classes.provenance["jurisdiction_partial"]["value"] == "New York State (excludes NYC)"


def test_a_whole_state_title_is_not_partial() -> None:
    scope = find_doc_scope([chunk("Appetite Guide - New York"), chunk("A list.", 2)], REF, US)
    assert scope is not None and scope.partial is None


def test_a_part_of_one_state_with_another_state_gives_no_scope() -> None:
    title = "Appetite Guide - New York City and Arizona"
    assert find_doc_scope([chunk(title), chunk("A class list.", 2)], REF, US) is None


def test_a_quarantined_chunk_is_left_exactly_as_it_was() -> None:
    q = chunk("unreadable", 2, is_quarantined=True, quarantine_reason="unreadable_table: x")
    scope = find_doc_scope([chunk(TITLE), q], REF, US)
    assert enrich(q, REF, Context(country="US", document_scope=scope)) is q


@pytest.mark.parametrize("part", ["New York City", "New York State (excludes NYC)"])
def test_a_partial_title_states_its_own_partial_scope(part: str) -> None:
    """The title is the guide's statement of its scope, not a chunk inheriting one. A whole-state title
    reads its states from its own text; a partial one cannot (the part never reads as the state), and
    the title chunk was left `unknown`, the one chunk of the guide without US-NY. Found reviewing the
    first re-enrich halt, 2026-12-08 (ADR 0043)."""
    title, _ = run(chunk(f"Small Business Appetite Guide - {part}"), chunk("A class list.", 2))
    assert (title.jurisdiction_mode, title.jurisdictions) == ("explicit_inclusion", ("US-NY",))
    assert title.mode_inherited is False  # its own words, not inherited from itself
    assert title.provenance["jurisdiction_partial"]["value"] == part
    assert title.provenance["scope_resolution"]["value"] == "expanded"


def test_a_whole_state_title_still_reads_its_own_states() -> None:
    (title,) = run(chunk(TITLE))
    assert (title.jurisdictions, title.mode_inherited) == (("US-AZ",), False)
    assert "jurisdiction_partial" not in title.provenance


def test_a_reader_section_list_chunk_is_never_the_title_but_inherits_it() -> None:
    """ADR 0053: a section chunk on the title page must not make a second title (which would take the
    scope away from every prose chunk); it inherits the title like any chunk."""
    section = chunk("Small Business Appetite Guide - Nevada", chunk_kind="list")  # a title's shape
    assert find_doc_scope([chunk(TITLE), section], REF, US) is not None  # still ONE title
    _, classes, sec = run(
        chunk(TITLE), chunk("A class list.", 2), chunk("Class A", chunk_kind="list")
    )
    assert classes.jurisdictions == ("US-AZ",) and classes.mode_inherited
    assert sec.jurisdictions == ("US-AZ",) and sec.mode_inherited


# ---- ADR 0072 decision 5: a territory the guide states for itself -----------------------------------

AVAILABLE = "Broad Binding Appetite Property General Liability\nAvailable in all 50 states\nPrefer regional experts"  # fmt: skip


def test_a_line_saying_the_guide_is_available_in_all_states_gives_its_silent_chunks_all_states() -> (
    None
):
    """Real: IAT's binding guide says "Available in all 50 states" on a line of its own."""
    _, stated, silent = run(chunk("2025 Binding Guide"), chunk(AVAILABLE, 2), chunk("Roofing: Preferred.", 3))  # fmt: skip
    assert {"US-TX", "US-AZ", "US-DC"} <= set(silent.jurisdictions) and silent.mode_inherited
    assert silent.provenance["jurisdictions"]["evidence_span"] == "Available in all 50 states"
    assert {"US-TX", "US-AZ"} <= set(stated.jurisdictions) and not stated.mode_inherited


@pytest.mark.parametrize(
    "text",
    [
        "AXIS Insurance Company, an Illinois insurer licensed in all 50 states and the District of Columbia.",
        "Lite MFG and Product driven risks: All states",
        "Available in all 50 states, subject to underwriting approval",
        "Some products may not be available in all 50 states",
    ],
)
def test_a_licence_a_class_value_or_a_qualified_line_states_no_territory_for_the_guide(
    text: str,
) -> None:
    """A licence says where the carrier may write; a class's value speaks for that class; a qualified
    or hedged line is no statement of coverage everywhere (ADR 0072, measured on the corpus)."""
    assert (
        find_doc_scope(
            [chunk("2025 Guide"), chunk(text, 2), chunk("Roofing: Preferred.", 3)], REF, US
        )
        is None
    )


def test_a_title_naming_states_wins_over_an_availability_line() -> None:
    out = run(chunk(TITLE), chunk(AVAILABLE, 2), chunk("Roofing: Preferred.", 3))
    assert out[2].jurisdictions == ("US-AZ",)
