import time

import pytest

from core.retrieval.cache import CacheClient, cache_key

pytestmark = pytest.mark.unit

DEAD = "redis://127.0.0.1:1/0"  # nothing listens on port 1


def test_key_has_the_documented_shape() -> None:
    assert cache_key("dev", "retrieve", "agy_a", "abc") == "arv:dev:retrieve:agy_a:abc"


@pytest.mark.parametrize("bad", ["agy_a:b", "agy_a*", "", "agy_", "not_a_tenant"])
def test_a_malformed_tenant_id_cannot_enter_the_key(bad: str) -> None:
    with pytest.raises(ValueError):
        cache_key("dev", "retrieve", bad, "abc")


def test_different_tenants_never_share_a_key() -> None:
    assert cache_key("dev", "r", "agy_a", "h") != cache_key("dev", "r", "agy_b", "h")


async def test_get_failure_is_a_miss_not_an_error() -> None:
    cache = CacheClient(DEAD, "dev", 60)
    started = time.monotonic()
    assert await cache.get("retrieve", "agy_a", "h") is None
    assert time.monotonic() - started < 2  # degrades quickly: queries must not hang on the cache
    await cache.aclose()


async def test_set_failure_is_ignored() -> None:
    cache = CacheClient(DEAD, "dev", 60)
    await cache.set("retrieve", "agy_a", "h", b"v")  # must not raise
    await cache.aclose()
