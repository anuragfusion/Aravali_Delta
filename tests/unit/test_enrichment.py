"""Tiers 1 and 2 on one chunk: provenance, quarantine, and nothing guessed."""

from datetime import date

import pytest

from core.enrichment.deterministic import enrich
from core.enrichment.reference import Context, Reference
from core.enrichment.required import missing_fields
from core.enrichment.tier1_structural import bm25_text
from core.enrichment.tier2_dictionary import find_class_codes, find_effective_date
from core.models.ingest import IncomingChunk
from tests.unit.test_jurisdictions import JURS

pytestmark = pytest.mark.unit
REF, US = Reference(JURS), Context(country="US")


def chunk(text: str, **over: object) -> IncomingChunk:
    base = dict(
        chunk_hash="h", slot_key="s", stable_path="Guide > Table", display_path="Guide > Table",
        ordinal=0, text=text, token_count=5, chunk_kind="table_row",
        authority_type="carrier_published", page_start=3,
    )  # fmt: skip
    return IncomingChunk(**(base | over))  # type: ignore[arg-type]


def test_a_chunk_gets_a_mode_an_array_and_provenance_for_each_field() -> None:
    c = enrich(chunk("Roofing: write in TX and CA. Effective January 1, 2024."), REF, US)
    assert c.jurisdiction_mode == "explicit_inclusion" and c.jurisdictions == ("US-CA", "US-TX")
    assert c.effective_date == date(2024, 1, 1) and not c.effective_date_is_inferred
    p = c.provenance
    assert (
        p["jurisdictions"]["method"] == "pattern"
        and "TX and CA" in p["jurisdictions"]["evidence_span"]
    )
    assert p["page_start"] == {
        "value": 3,
        "method": "deterministic",
        "confidence": 1.0,
        "evidence_span": None,
    }
    assert not c.is_quarantined


def test_no_state_named_is_a_determined_unknown_and_is_not_quarantined() -> None:
    c = enrich(chunk("Roofing - General Liability: Preferred."), REF, US)
    assert c.jurisdiction_mode == "unknown" and c.jurisdictions == () and not c.is_quarantined


def test_a_chunk_with_no_citation_page_is_quarantined_not_written_with_a_null() -> None:
    c = enrich(chunk("Roofing: Preferred.", page_start=None), REF, US)
    assert c.is_quarantined and c.quarantine_reason == "enrichment_failed: page_start"


def test_an_already_quarantined_chunk_is_left_exactly_as_it_was() -> None:
    q = chunk("unreadable", is_quarantined=True, quarantine_reason="unreadable_table: x")
    assert enrich(q, REF, US) is q


def test_an_unexpanded_expression_keeps_its_text_and_says_why() -> None:
    c = enrich(chunk("All non-monopolistic states."), REF, Context(country="US", lob="WC"))
    assert c.jurisdictions == () and c.jurisdiction_mode == "all_except"
    assert (
        c.jurisdiction_expression
        and "not expanded" in c.provenance["jurisdiction_expansion"]["value"]
    )


def test_a_cover_date_is_inherited_and_marked_inferred_but_a_stated_date_wins() -> None:
    cover = Context(country="US", document_date=(date(2023, 6, 1), "Effective June 1, 2023"))
    inherited = enrich(chunk("Roofing: Preferred."), REF, cover)
    assert inherited.effective_date == date(2023, 6, 1) and inherited.effective_date_is_inferred
    own = enrich(chunk("Effective 2024-02-01. Roofing: Preferred."), REF, cover)
    assert own.effective_date == date(2024, 2, 1) and not own.effective_date_is_inferred


def test_dates_are_read_only_when_the_order_is_not_in_doubt() -> None:
    assert find_effective_date("Effective 1 March 2024")[0] == date(2024, 3, 1)  # type: ignore[index]
    assert find_effective_date("Effective: 03/15/2024")[0] == date(2024, 3, 15)  # type: ignore[index]
    assert find_effective_date("Effective 03/04/2024") is None  # 3 April or 4 March: not guessed
    assert find_effective_date("Effective February 30, 2024") is None
    assert find_effective_date("Revised in 2024") is None


def test_class_codes_always_carry_their_system_and_wrong_lengths_are_dropped() -> None:
    assert find_class_codes("NAICS 238160, 238220 and 238290") == [
        "NAICS:238160",
        "NAICS:238220",
        "NAICS:238290",
    ]
    assert find_class_codes("SIC 1731; NCCI class code 5645") == ["SIC:1731", "NCCI:5645"]
    assert find_class_codes("NAICS 2381") == []  # not a six-digit NAICS code
    assert find_class_codes("class 5645") == []  # no system named: no system is assumed


def test_a_chunk_kind_with_no_rule_yet_is_never_waved_through() -> None:
    assert missing_fields(chunk("x", chunk_kind="sop_rule", jurisdiction_mode="unknown")) == [
        "unsupported_chunk_kind"
    ]


def test_the_lexical_text_is_the_path_and_text_without_punctuation() -> None:
    assert bm25_text(chunk("Roofing - GL: Preferred.")) == "guide table roofing gl preferred"


def scope(text: str, **ctx: object) -> str:
    c = enrich(chunk(text), REF, Context(country="US", **ctx))  # type: ignore[arg-type]
    return str(c.provenance["scope_resolution"]["value"])


def test_a_scope_is_expanded_blocked_on_a_reference_value_or_unknown() -> None:
    """Three states, because only the middle one is work that can be redone: the chunks to
    re-run the day someone verifies a private_market value."""
    assert scope("We write in all states.") == "expanded"
    assert scope("Written in CA, TX and FL.") == "expanded"
    assert scope("All non-monopolistic states.", lob="WC") == "blocked_on_reference"
    assert scope("Roofing - GL: Preferred.") == "unknown"
    assert scope("Appetite varies by state.") == "unknown"
    assert scope("All products may not be available in all states") == "unknown"


def test_a_scope_blocked_for_want_of_a_line_of_business_is_not_a_reference_to_verify() -> None:
    """Verifying private_market will not unblock it: the line of business is what is missing."""
    assert scope("All non-monopolistic states.") == "unknown"


def test_an_exception_that_cannot_be_read_is_unknown_not_waiting_on_a_reference() -> None:
    assert scope("All states except those with coastal exposure.") == "unknown"
