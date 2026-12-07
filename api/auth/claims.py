"""The claims of ADR 0031, checked as one pure function. The two hard rules live here, in the token
check, and not in application logic: `tenant_id` is REQUIRED for agency roles and FORBIDDEN for platform
roles. `GLOBAL` is never a tenant claim (invariant 18)."""

from collections.abc import Mapping
from dataclasses import dataclass

from core.models.context import TenantContext, TenantContextError

AGENCY_ROLES = ("agency_user", "agency_reviewer")
PLATFORM_ROLES = ("fbspl_reviewer", "service")


class TokenRejected(Exception):
    """A token that verified but may not be used, or one that did not verify. 401: the token is not
    valid. 403: the token is genuine and says something Aravali refuses."""

    def __init__(self, reason: str, status: int = 403) -> None:
        super().__init__(reason)
        self.reason, self.status = reason, status


@dataclass(frozen=True)
class Principal:
    sub: str
    role: str
    tenant: TenantContext | None  # None for platform roles, always
    business_unit_id: str | None = None


def _text(claims: Mapping[str, object], name: str) -> str | None:
    v = claims.get(name)
    return v.strip() if isinstance(v, str) and v.strip() else None


def _tenant(claims: Mapping[str, object], role: str) -> TenantContext | None:
    if role in PLATFORM_ROLES:
        if "tenant_id" in claims:  # even an empty one: the claim itself is what is forbidden
            raise TokenRejected(f"a {role} token may not carry a tenant")
        return None
    tenant = _text(claims, "tenant_id")
    if tenant is None:
        raise TokenRejected(f"a {role} token must carry a tenant")
    try:
        return TenantContext(tenant)
    except TenantContextError as exc:
        raise TokenRejected("the token's tenant is not an agency tenant") from exc


def parse_claims(claims: Mapping[str, object]) -> Principal:
    role = claims.get("role")
    if role not in (*AGENCY_ROLES, *PLATFORM_ROLES):
        raise TokenRejected("the token's role is not one Aravali knows")
    sub = _text(claims, "sub")
    if sub is None:
        raise TokenRejected("the token does not say who the user is")
    unit = claims.get("business_unit_id")
    if unit is not None and not isinstance(unit, str):
        raise TokenRejected("business_unit_id must be text")
    return Principal(sub, str(role), _tenant(claims, str(role)), unit)
