"""Retrieval cache client. Never authoritative: any failure falls through to Postgres.

Key: arv:{env}:{purpose}:{tenant_id}:{hash}. The tenant id is in the key itself, so a tenant's
cache can be dropped by scan and a cross-tenant collision is impossible by construction.
The digest is built by `CacheKeyInputs` from RESOLVED filters and the corpus epochs read, never
from embedding similarity (invariant 14); a caller cannot supply a free-form digest.
"""

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

from core.models.context import is_valid_tenant_id
from core.retrieval.keys import CacheKeyInputs

log = structlog.get_logger()


def cache_key(env: str, purpose: str, tenant_id: str, inputs: CacheKeyInputs) -> str:
    """The only way to build a key: the digest comes from typed, resolved inputs (invariant 14)."""
    if not is_valid_tenant_id(tenant_id):
        raise ValueError(f"malformed tenant id: {tenant_id!r}")
    if tenant_id not in inputs.epochs:
        raise ValueError("the tenant's own corpus epoch must be part of the key")
    return f"arv:{env}:{purpose}:{tenant_id}:{inputs.digest()}"


class CacheClient:
    def __init__(self, url: str, env: str, ttl_seconds: int) -> None:
        self._redis: Redis = Redis.from_url(url, socket_connect_timeout=0.25, socket_timeout=0.25)
        self._env = env
        self._ttl = ttl_seconds

    async def get(self, purpose: str, tenant_id: str, inputs: CacheKeyInputs) -> bytes | None:
        try:
            return await self._redis.get(cache_key(self._env, purpose, tenant_id, inputs))  # type: ignore[no-any-return]
        except (RedisError, OSError, TimeoutError) as exc:
            log.warning("cache_get_failed", error=exc.__class__.__name__)
            return None

    async def set(self, purpose: str, tenant_id: str, inputs: CacheKeyInputs, value: bytes) -> None:
        try:
            await self._redis.set(
                cache_key(self._env, purpose, tenant_id, inputs), value, ex=self._ttl
            )
        except (RedisError, OSError, TimeoutError) as exc:
            log.debug("cache_set_failed", error=exc.__class__.__name__)

    async def erase_tenant(self, tenant_id: str) -> int:
        """Drop every key of one tenant (offboarding). Unlike get/set it RAISES on failure: a receipt
        that says the cache was erased must be true. A malformed id is refused, never used as a glob."""
        if not is_valid_tenant_id(tenant_id):
            raise ValueError(f"malformed tenant id: {tenant_id!r}")
        keys = [
            k async for k in self._redis.scan_iter(f"arv:{self._env}:*:{tenant_id}:*", count=500)
        ]
        return int(await self._redis.delete(*keys)) if keys else 0

    async def aclose(self) -> None:
        await self._redis.aclose()
