"""Retrieval cache client. Never authoritative: any failure falls through to Postgres.

Key: arv:{env}:{purpose}:{tenant_id}:{hash}. The tenant id is in the key itself, so a tenant's
cache can be dropped by scan and a cross-tenant collision is impossible by construction.
The hash must be built from RESOLVED filters, never embedding similarity (invariant 14).
"""

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

from core.models.context import is_valid_tenant_id

log = structlog.get_logger()


def cache_key(env: str, purpose: str, tenant_id: str, digest: str) -> str:
    if not is_valid_tenant_id(tenant_id):
        raise ValueError(f"malformed tenant id: {tenant_id!r}")
    return f"arv:{env}:{purpose}:{tenant_id}:{digest}"


class CacheClient:
    def __init__(self, url: str, env: str, ttl_seconds: int) -> None:
        self._redis: Redis = Redis.from_url(url, socket_connect_timeout=0.25, socket_timeout=0.25)
        self._env = env
        self._ttl = ttl_seconds

    async def get(self, purpose: str, tenant_id: str, digest: str) -> bytes | None:
        try:
            return await self._redis.get(cache_key(self._env, purpose, tenant_id, digest))  # type: ignore[no-any-return]
        except (RedisError, OSError, TimeoutError) as exc:
            log.warning("cache_get_failed", error=exc.__class__.__name__)
            return None

    async def set(self, purpose: str, tenant_id: str, digest: str, value: bytes) -> None:
        try:
            await self._redis.set(
                cache_key(self._env, purpose, tenant_id, digest), value, ex=self._ttl
            )
        except (RedisError, OSError, TimeoutError) as exc:
            log.debug("cache_set_failed", error=exc.__class__.__name__)

    async def aclose(self) -> None:
        await self._redis.aclose()
