"""ADR 0059: text of unknown state is asked for separately and only where "all states" reaches. Pure."""

import pytest

from core.models.search import Filters, SearchRequest
from core.retrieval.filters import reachable
from core.retrieve_all import RetrieveRequest

REACH = frozenset({"US-TX", "US-DC", "CA-ON"})


def test_the_unconfirmed_list_is_off_unless_asked_for() -> None:
    assert RetrieveRequest(query="q").include_unconfirmed is False
    assert SearchRequest("q").unconfirmed is None


def test_a_filter_is_for_confirmed_states_or_for_unknown_ones_never_both() -> None:
    with pytest.raises(ValueError, match="never both"):
        Filters(("US-TX",), blind_countries=("US",))


def test_the_unconfirmed_search_must_name_a_country() -> None:
    """Without one it would be an unfiltered search, and unfiltered is "all states" (invariant 2)."""
    with pytest.raises(ValueError, match="needs a country"):
        SearchRequest("q", unconfirmed=Filters())


def test_a_territory_is_never_reached() -> None:
    assert reachable(("US-GU",), REACH) == {}
    assert reachable(("US-GU", "US-TX", "US-DC"), REACH) == {"US": ("US-TX", "US-DC")}


def test_states_are_kept_apart_by_country() -> None:
    assert reachable(("US-TX", "CA-ON"), REACH) == {"US": ("US-TX",), "CA": ("CA-ON",)}


def test_no_reference_data_reaches_nowhere() -> None:
    assert reachable(("US-TX",), frozenset()) == {}
