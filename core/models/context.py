"""Tenant context. Built from the validated JWT claim in api/deps/ and from the run row in worker/.

Fails closed: a context that is missing, malformed or equal to GLOBAL cannot be constructed.
"""

import re
from dataclasses import dataclass
from uuid import UUID

GLOBAL = "GLOBAL"
TENANT_ID_RE = re.compile(r"^agy_[a-z0-9]+$")


class TenantContextError(ValueError):
    pass


class TenantNotActiveError(Exception):
    """The tenant is being offboarded or has been: serving it would return partial data (ADR 0034)."""


def is_valid_tenant_id(value: str) -> bool:
    """True for GLOBAL or an agency id. Mirrors the database domain tenant_id_t."""
    return value == GLOBAL or TENANT_ID_RE.fullmatch(value) is not None


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    user_sub: str | None = None
    role: str | None = None
    business_unit_id: UUID | None = None
    # Resolved server-side from tenant_group_sharing, never from the caller (docs/13).
    group_scopes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.tenant_id == GLOBAL:
            raise TenantContextError("an agency context can never be GLOBAL")
        if not is_valid_tenant_id(self.tenant_id):
            raise TenantContextError(f"malformed tenant id: {self.tenant_id!r}")


@dataclass(frozen=True)
class CallScope:
    """Whose call a model call is, for metadata and spend. Pure data, so retrieval and enrichment can
    name it without importing the HTTP client."""

    tenant_id: str  # 'GLOBAL' is valid here: global ingestion also spends
    trace_id: str
