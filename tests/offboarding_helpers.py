"""Fake ports for offboarding tests: every store records what it was asked, and any can be made to fail."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session


@dataclass
class FakeStores:
    cache_removed: int = 3
    keys_removed: int = 4
    objects_removed: int = 2
    fail_objects_once: bool = False
    fail_provision: bool = False
    revoked_after_failure: int = 0
    calls: list[str] = field(default_factory=list)

    async def erase_tenant(self, tenant_id: str) -> int:  # the cache
        self.calls.append(f"cache:{tenant_id}")
        return self.cache_removed

    async def revoke_tenant(self, tenant_id: str) -> int:  # the gateway keys
        self.calls.append(f"keys:{tenant_id}")
        self.revoked_after_failure += 1
        return self.keys_removed

    async def provision_tenant(self, tenant_id: str) -> list[Any]:  # the gateway, at onboarding
        from core.models.offboarding import NewKey

        self.calls.append(f"provision:{tenant_id}")
        if self.fail_provision:
            raise ConnectionError("gateway is down")
        return [
            NewKey(t, f"sk-{t}-{tenant_id}", f"hash-{t}-{tenant_id}")
            for t in ("classify", "extract")
        ]

    async def create_key(self, tenant_id: str) -> str:  # the KMS
        return f"key-{tenant_id}"

    async def delete_tenant(self, tenant_id: str) -> int:  # the object store
        self.calls.append(f"objects:{tenant_id}")
        if self.fail_objects_once:
            self.fail_objects_once = False
            raise ConnectionError("object store is down")
        return self.objects_removed

    async def revoke_key(self, key_id: str) -> None:  # the KMS
        self.calls.append(f"kms:{key_id}")


async def tenant_tables(engines: Any) -> list[str]:
    """Every table with a tenant_id column, read from the catalogue: the list cannot go stale."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        rows = await s.execute(
            text(
                "SELECT DISTINCT table_name FROM information_schema.columns "
                "WHERE column_name = 'tenant_id' AND table_schema = 'public' ORDER BY 1"
            )
        )
        return [r[0] for r in rows]


async def counts(engines: Any, tenant_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    async with plain_session(engines[DbRole.SERVICE]) as s:
        for table in await tenant_tables(engines):
            q = text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t")  # noqa: S608 - catalogue names
            out[table] = (await s.execute(q, {"t": tenant_id})).scalar_one()
    return out
