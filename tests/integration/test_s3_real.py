"""The adapter against a real S3-compatible endpoint. Skipped unless one is configured, so
`make test` never needs an object store. Set S3_ENDPOINT_URL (and the key variables)."""

import socket
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from core.config.settings import Settings
from core.storage.s3 import S3Store

pytestmark = pytest.mark.integration


async def test_put_get_size_and_delete_on_a_real_endpoint(settings: Settings) -> None:
    if not settings.s3_endpoint_url:
        pytest.skip("no S3-compatible endpoint configured (S3_ENDPOINT_URL)")
    host = urlsplit(settings.s3_endpoint_url)
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((host.hostname or "localhost", host.port or 443)) != 0:
            pytest.skip("the S3 endpoint is configured but not running (`make storage`)")
    store = S3Store(settings)
    await store.ensure_bucket()
    tenant, key = f"agy_t{uuid4().hex[:10]}", f"runs/{uuid4()}"
    await store.put(tenant, key, b"hello")
    assert await store.get(tenant, key) == b"hello" and await store.size(tenant, key) == 5
    assert await store.delete_tenant(tenant) == 1
