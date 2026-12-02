"""Object storage and KMS ports. Protocols only in Phase A.

The boto3 implementation and the KMS stub arrive in Phase G, where offboarding first needs them.
core.storage is the one core package allowed to import boto3 (add the import-linter ignore then).
"""

from typing import Protocol


class ObjectStore(Protocol):
    async def put(self, tenant_id: str, key: str, data: bytes) -> None: ...
    async def get(self, tenant_id: str, key: str) -> bytes: ...
    async def delete_tenant(self, tenant_id: str) -> int:
        """Erase every object for one tenant. Returns the count removed."""
        ...


class KeyManager(Protocol):
    async def create_key(self, tenant_id: str) -> str: ...
    async def revoke_key(self, key_id: str) -> None: ...
