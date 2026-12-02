"""The two Redis instances have opposite eviction policies; swapping them is a silent data bug."""

import pytest
import redis.asyncio as aioredis

from core.config.settings import Settings

pytestmark = pytest.mark.integration


async def policy(url: str) -> str:
    client = aioredis.from_url(url)
    try:
        return (await client.config_get("maxmemory-policy"))["maxmemory-policy"]  # type: ignore[no-any-return]
    finally:
        await client.aclose()


async def test_queue_never_evicts(settings: Settings) -> None:
    assert await policy(settings.redis_queue_url) == "noeviction"


async def test_cache_evicts_least_recently_used(settings: Settings) -> None:
    assert await policy(settings.redis_cache_url) == "allkeys-lru"
