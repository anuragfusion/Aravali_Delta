"""Object storage and KMS ports. `s3.py` is the object-store adapter (S3 or any S3-compatible store);
the KMS stub arrives in Phase G, where offboarding first needs it. core.storage is the one package
allowed to import boto3, and an import-linter contract enforces it (docs/decisions/0021).
"""

from typing import Protocol


class ObjectStore(Protocol):
    async def put(self, tenant_id: str, key: str, data: bytes) -> None: ...
    async def get(self, tenant_id: str, key: str) -> bytes: ...
    async def size(self, tenant_id: str, key: str) -> int:
        """Bytes in the object, without reading it: a size limit is checked BEFORE a download."""
        ...

    async def delete_tenant(self, tenant_id: str) -> int:
        """Erase every object for one tenant. Returns the count removed."""
        ...


class KeyManager(Protocol):
    async def create_key(self, tenant_id: str) -> str: ...
    async def revoke_key(self, key_id: str) -> None: ...
