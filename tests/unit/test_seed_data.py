import re
from collections import Counter

import pytest

from seeds.jurisdictions import jurisdiction_rows

pytestmark = pytest.mark.unit

ROWS = jurisdiction_rows()


def test_counts_match_the_spec() -> None:
    by_country = Counter(r["country"] for r in ROWS)
    assert by_country == {"US": 56, "CA": 13}
    kinds = Counter((r["country"], r["kind"]) for r in ROWS)
    assert kinds[("US", "state")] == 50
    assert kinds[("US", "district")] == 1
    assert kinds[("US", "territory")] == 5
    assert kinds[("CA", "province")] == 10
    assert kinds[("CA", "territory")] == 3


def test_all_states_means_51_never_the_territories() -> None:
    expandable = [r for r in ROWS if r["country"] == "US" and r["kind"] in ("state", "district")]
    assert len(expandable) == 51


def test_codes_are_unique_iso_3166_2_shaped() -> None:
    codes = [r["code"] for r in ROWS]
    assert len(codes) == len(set(codes))
    assert all(re.fullmatch(r"(US|CA)-[A-Z]{2}", c) for c in codes)


def test_the_five_us_territories_are_the_expected_ones() -> None:
    territories = {r["code"] for r in ROWS if r["country"] == "US" and r["kind"] == "territory"}
    assert territories == {"US-PR", "US-GU", "US-VI", "US-AS", "US-MP"}


def test_seed_rows_state_no_unverified_fact() -> None:
    """regulator_name and private_market are never seeded: they ship NULL (docs/verify.md)."""
    assert all(set(r) == {"code", "country", "name", "kind"} for r in ROWS)
