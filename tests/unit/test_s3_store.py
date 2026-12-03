"""The object-store adapter: tenant prefixes, no way out of them, and size without a download."""

import io
from collections.abc import Iterator
from typing import Any

import pytest

from core.config.settings import Settings
from core.storage.s3 import S3Store, StorageKeyError, object_key

pytestmark = pytest.mark.unit


class FakeS3:
    """Just enough of a boto3 client; it records what was asked of it."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.calls: list[str] = []

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> None:  # noqa: N803
        self.calls.append("put")
        self.objects[Key] = Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        self.calls.append("get")
        return {"Body": io.BytesIO(self.objects[Key])}

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        self.calls.append("head")
        return {"ContentLength": len(self.objects[Key])}

    def get_paginator(self, name: str) -> "FakeS3":
        return self

    def paginate(self, Bucket: str, Prefix: str) -> Iterator[dict[str, Any]]:  # noqa: N803
        keys = [k for k in self.objects if k.startswith(Prefix)]
        yield {"Contents": [{"Key": k} for k in keys[:2]]} if keys else {}
        if len(keys) > 2:
            yield {"Contents": [{"Key": k} for k in keys[2:]]}

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:  # noqa: N803
        for o in Delete["Objects"]:
            del self.objects[o["Key"]]


def store(settings: Settings) -> tuple[S3Store, FakeS3]:
    fake = FakeS3()
    return S3Store(settings, client=fake), fake


async def test_an_object_round_trips_under_its_tenants_prefix(settings: Settings) -> None:
    s, fake = store(settings)
    await s.put("agy_acme", "runs/1.pdf", b"%PDF-data")
    assert list(fake.objects) == ["agy_acme/runs/1.pdf"]
    assert await s.get("agy_acme", "runs/1.pdf") == b"%PDF-data"


async def test_size_asks_the_store_and_never_reads_the_object(settings: Settings) -> None:
    s, fake = store(settings)
    await s.put("GLOBAL", "g/guide.pdf", b"x" * 1234)
    fake.calls.clear()
    assert await s.size("GLOBAL", "g/guide.pdf") == 1234
    assert fake.calls == ["head"]  # no "get": a 2 GB file is refused without being pulled


@pytest.mark.parametrize(
    "tenant,key",
    [
        ("agy_acme", "../agy_other/runs/1.pdf"),
        ("agy_acme", "runs/../../agy_other/x"),
        ("agy_acme", "/etc/passwd"),
        ("agy_acme", "a//b"),
        ("agy_acme", ""),
        ("agy_a/../b", "x"),
        ("someone", "x"),
        ("", "x"),
    ],
)
def test_a_key_or_tenant_that_could_leave_the_prefix_is_refused(tenant: str, key: str) -> None:
    with pytest.raises(StorageKeyError):
        object_key(tenant, key)


async def test_one_tenant_cannot_read_anothers_object_by_naming_it(settings: Settings) -> None:
    s, fake = store(settings)
    await s.put("agy_a", "runs/1.pdf", b"a-secret")
    with pytest.raises(KeyError):  # the fake has no such key: it was looked up under agy_b/
        await s.get("agy_b", "runs/1.pdf")
    with pytest.raises(StorageKeyError):
        await s.get("agy_b", "../agy_a/runs/1.pdf")


async def test_delete_tenant_removes_only_that_tenants_objects_across_pages(
    settings: Settings,
) -> None:
    s, fake = store(settings)
    for i in range(5):
        await s.put("agy_a", f"runs/{i}", b"x")
    await s.put("agy_ab", "runs/0", b"keep")  # a prefix that merely starts the same
    await s.put("agy_b", "runs/0", b"keep")
    assert await s.delete_tenant("agy_a") == 5
    assert sorted(fake.objects) == ["agy_ab/runs/0", "agy_b/runs/0"]
