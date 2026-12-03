"""The object store on S3 or any S3-compatible service (docs/12). The only module that imports boto3.

Every key is stored under the tenant's own prefix, built here and nowhere else, so a caller that
passes another tenant's key, a path with `..`, or an absolute path cannot leave its prefix.
"""

import asyncio
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]

from core.config.settings import Settings
from core.models.context import is_valid_tenant_id


class StorageKeyError(ValueError):
    """A tenant id or object key that could address another tenant's objects."""


def object_key(tenant_id: str, key: str) -> str:
    parts = key.split("/")
    if (
        not is_valid_tenant_id(tenant_id)
        or not key
        or key.startswith("/")
        or ".." in parts
        or "" in parts
    ):
        raise StorageKeyError("invalid tenant id or object key")
    return f"{tenant_id}/{key}"


class S3Store:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._bucket = settings.s3_bucket
        self._client = client or boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=_secret(settings.s3_access_key),
            aws_secret_access_key=_secret(settings.s3_secret_key),
            config=Config(retries={"max_attempts": 3}, s3={"addressing_style": "path"}),
        )

    async def put(self, tenant_id: str, key: str, data: bytes) -> None:
        k = object_key(tenant_id, key)
        await asyncio.to_thread(self._client.put_object, Bucket=self._bucket, Key=k, Body=data)

    async def get(self, tenant_id: str, key: str) -> bytes:
        k = object_key(tenant_id, key)
        res = await asyncio.to_thread(self._client.get_object, Bucket=self._bucket, Key=k)
        body: bytes = await asyncio.to_thread(res["Body"].read)
        return body

    async def size(self, tenant_id: str, key: str) -> int:
        k = object_key(tenant_id, key)
        head = await asyncio.to_thread(self._client.head_object, Bucket=self._bucket, Key=k)
        return int(head["ContentLength"])

    async def delete_tenant(self, tenant_id: str) -> int:
        """Erase every object under this tenant's prefix. Returns the count removed."""
        prefix = object_key(tenant_id, "x")[:-1]  # validates the tenant; the prefix ends in "/"
        return await asyncio.to_thread(self._delete_prefix, prefix)

    def _delete_prefix(self, prefix: str) -> int:
        removed = 0
        for page in self._client.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket, Prefix=prefix
        ):
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self._client.delete_objects(Bucket=self._bucket, Delete={"Objects": keys})
                removed += len(keys)
        return removed


def _secret(value: Any) -> str | None:
    return value.get_secret_value() if value is not None else None
