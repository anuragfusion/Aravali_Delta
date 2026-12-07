"""The real stores behind offboarding: the cache, the gateway keys, the object store and the KMS."""

import httpx

from core.config.settings import Settings
from core.llm.keys import GatewayKeys
from core.models.offboarding import OnboardPorts, Ports
from core.retrieval.cache import CacheClient
from core.storage.kms import LocalKeyManager
from core.storage.s3 import S3Store


def build_ports(settings: Settings, http: httpx.AsyncClient) -> Ports:
    cache = CacheClient(settings.redis_cache_url, settings.env, settings.cache_ttl_seconds)
    return Ports(
        cache=cache, gateway_keys=GatewayKeys(http, settings), objects=S3Store(settings),
        kms=LocalKeyManager(),
    )  # fmt: skip


def build_onboard_ports(settings: Settings, http: httpx.AsyncClient) -> OnboardPorts:
    return OnboardPorts(
        kms=LocalKeyManager(), keys=GatewayKeys(http, settings),
        limits=(settings.key_rpm_limit, settings.key_daily_budget_usd),
    )  # fmt: skip
