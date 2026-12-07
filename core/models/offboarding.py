"""Offboarding types: the ports the procedure talks to and the receipt it returns (ADR 0034)."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from core.storage.ports import KeyManager, ObjectStore


class CacheEraser(Protocol):
    async def erase_tenant(self, tenant_id: str) -> int:
        """Delete every cache key of one tenant. Returns the count removed."""
        ...


class GatewayKeyRevoker(Protocol):
    async def revoke_tenant(self, tenant_id: str) -> int:
        """Revoke the tenant's virtual keys at the gateway. Returns the count asked for."""
        ...


@dataclass(frozen=True)
class NewKey:
    """A virtual key as created: the secret goes to the caller once, only its hash is stored."""

    task: str
    key: str
    key_hash: str


class GatewayKeyProvisioner(Protocol):
    async def provision_tenant(self, tenant_id: str) -> list[NewKey]: ...
    async def revoke_tenant(self, tenant_id: str) -> int: ...


@dataclass(frozen=True)
class OnboardPorts:
    kms: KeyManager
    keys: GatewayKeyProvisioner
    limits: tuple[int, Decimal]  # (requests per minute, daily budget in USD) per key


@dataclass(frozen=True)
class Ports:
    cache: CacheEraser
    gateway_keys: GatewayKeyRevoker
    objects: ObjectStore
    kms: KeyManager


@dataclass(frozen=True)
class StoreReceipt:
    store: str
    deleted: int
    before: int | None = None  # rows, for a table; None for an external store
    after: int | None = None


@dataclass(frozen=True)
class OffboardReceipt:
    tenant_id: str
    completed: bool
    stores: tuple[StoreReceipt, ...] = field(default_factory=tuple)


class TenantProtectedError(Exception):
    """GLOBAL is not a tenant and is never offboarded."""


class TenantNotFoundError(Exception):
    pass


class TenantExistsError(Exception):
    pass


class TenantIdRetiredError(Exception):
    """The id belonged to an offboarded tenant: reusing it would make old receipts read as a new agency's."""


class InvalidTenantIdError(ValueError):
    pass
