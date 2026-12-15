"""A retrieve request is refused at construction when it asks for what cannot be answered honestly
(ADR 0029 item 2): a class code filter would always answer empty, and empty reads as a gap."""

import pytest

from core.retrieve_all import ClassCodesNotSupportedError, RetrieveRequest


def test_a_non_empty_class_codes_is_refused_not_answered_empty():
    with pytest.raises(ClassCodesNotSupportedError):
        RetrieveRequest(query="q", class_codes=("NAICS:238160",))


def test_an_empty_class_codes_is_fine_and_the_defaults_name_no_tenant():
    r = RetrieveRequest(query="q")
    assert (r.class_codes, r.jurisdictions, r.carrier_ids, r.k, r.include_global) == (
        (),
        (),
        (),
        8,
        True,
    )
    assert not hasattr(r, "tenant_id")  # invariant 18


def test_k_below_one_is_refused():
    with pytest.raises(ValueError, match="k must be at least 1"):
        RetrieveRequest(query="q", k=0)


def test_a_malformed_state_is_refused_never_a_quiet_gap():
    with pytest.raises(ValueError, match="unresolved filter values"):
        RetrieveRequest(query="q", jurisdictions=("Texas",))


def test_the_order_is_todays_by_default_and_an_unknown_order_is_refused():
    """ADR 0063: "topic" is opt-in; a consumer that sends nothing gets today's two lists."""
    assert RetrieveRequest(query="q").order == "state"
    assert RetrieveRequest(query="q", order="topic").order == "topic"
    with pytest.raises(ValueError, match="order"):
        RetrieveRequest(query="q", order="relevance")
