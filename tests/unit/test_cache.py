import time

import pytest

from core.retrieval.cache import CacheClient, cache_key
from core.retrieval.keys import CacheKeyInputs

pytestmark = pytest.mark.unit


def inputs(**over: object) -> CacheKeyInputs:
    base: dict[str, object] = {
        "query_hash": "q1",
        "jurisdictions": ("US-TX",),
        "carrier_ids": ("c1",),
        "lob_codes": ("gl",),
        "class_codes": ("NAICS:238160",),
        "include_global": True,
        "include_unconfirmed": False,
        "k": 5,
        "order": "state",
        "submission_id": None,
        "submission_profile_version": None,
        "tenant_group_scope": (),
        "authority_context": "sop-v1",
        "epochs": {"agy_a": 1, "GLOBAL:c1": 4},
        "retrieval_config_version": "cfg-1",
    }
    return CacheKeyInputs(**(base | over))  # type: ignore[arg-type]


DEAD = "redis://127.0.0.1:1/0"  # nothing listens on port 1


def test_key_has_the_documented_shape() -> None:
    assert (
        cache_key("dev", "retrieve", "agy_a", inputs())
        == f"arv:dev:retrieve:agy_a:{inputs().digest()}"
    )


@pytest.mark.parametrize("bad", ["agy_a:b", "agy_a*", "", "agy_", "not_a_tenant"])
def test_a_malformed_tenant_id_cannot_enter_the_key(bad: str) -> None:
    with pytest.raises(ValueError):
        cache_key("dev", "retrieve", bad, inputs())


def test_different_tenants_never_share_a_key() -> None:
    assert cache_key("dev", "r", "agy_a", inputs()) != cache_key(
        "dev", "r", "agy_b", inputs(epochs={"agy_b": 1, "GLOBAL:c1": 4})
    )


async def test_get_failure_is_a_miss_not_an_error() -> None:
    cache = CacheClient(DEAD, "dev", 60)
    started = time.monotonic()
    assert await cache.get("retrieve", "agy_a", inputs()) is None
    assert time.monotonic() - started < 2  # degrades quickly: queries must not hang on the cache
    await cache.aclose()


async def test_set_failure_is_ignored() -> None:
    cache = CacheClient(DEAD, "dev", 60)
    await cache.set("retrieve", "agy_a", inputs(), b"v")  # must not raise
    await cache.aclose()


CHANGES: dict[str, dict[str, object]] = {
    "query": {"query_hash": "q2"},
    "state": {"jurisdictions": ("US-TN",)},
    "carrier": {"carrier_ids": ("c2",)},
    "line": {"lob_codes": ("wc",)},
    "class": {"class_codes": ("SIC:1761",)},
    "global flag": {"include_global": False, "epochs": {"agy_a": 1}},
    "unconfirmed flag": {"include_unconfirmed": True},
    "k": {"k": 10},
    "order": {"order": "topic"},  # ADR 0063: the same chunks in another order are another answer
    "submission": {"submission_id": "s1", "submission_profile_version": "p1"},
    "groups": {"tenant_group_scope": ("g1",)},
    "edited SOP": {"authority_context": "sop-v2"},
    "tenant epoch": {"epochs": {"agy_a": 2, "GLOBAL:c1": 4}},
    "global epoch": {"epochs": {"agy_a": 1, "GLOBAL:c1": 5}},
    "config": {"retrieval_config_version": "cfg-2"},
}


@pytest.mark.parametrize("name", sorted(CHANGES))
def test_every_input_changes_the_key(name: str) -> None:
    """Texas and Tennessee, a new epoch, an edited SOP, a config change: all must miss."""
    assert inputs(**CHANGES[name]).digest() != inputs().digest()


def test_order_of_resolved_sets_does_not_matter() -> None:
    assert (
        inputs(jurisdictions=("US-TX", "US-TN")).digest()
        == inputs(jurisdictions=("US-TN", "US-TX")).digest()
    )


def test_a_submission_id_without_its_profile_version_is_refused() -> None:
    with pytest.raises(ValueError):
        inputs(submission_id="s1")


def test_a_key_without_epochs_is_refused() -> None:
    with pytest.raises(ValueError):
        inputs(epochs={})


def test_the_tenants_own_epoch_must_be_in_the_key() -> None:
    with pytest.raises(ValueError):
        cache_key("dev", "r", "agy_a", inputs(epochs={"agy_z": 1, "GLOBAL:c1": 4}))


def test_including_global_without_a_global_epoch_is_refused() -> None:
    with pytest.raises(ValueError):
        inputs(epochs={"agy_a": 1})
