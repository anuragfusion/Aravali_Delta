"""JWT to tenant context. The ONLY place tenant_id is derived (invariant 18).

The tenant comes from the validated token's claim and from nowhere else. A request that also
names a tenant in a query parameter, a header or a JSON body is refused with 403 rather than
ignored: ignoring it hides a client that believes it is choosing the tenant.
"""

import json
from dataclasses import dataclass

from fastapi import HTTPException, Request

from api.auth.claims import Principal, TokenRejected
from api.auth.jwks import JwksUnavailable
from api.auth.verify import verify_token
from core.models.context import TenantContext

TENANT_NAMES = {"tenant_id", "tenant", "x-tenant-id", "x-tenant"}
_MAX_BODY_SCAN = 64 * 1024
_MAX_DEPTH = 8


def _names_a_tenant(keys: list[str]) -> bool:
    return any(k.lower() in TENANT_NAMES for k in keys)


def _all_keys(node: object, depth: int = 0) -> list[str]:
    """Every object key at any depth: a tenant hidden in a nested object is still a tenant."""
    if depth > _MAX_DEPTH:
        raise HTTPException(422, "request body is nested too deeply")
    if isinstance(node, dict):
        return [*node, *(k for v in node.values() for k in _all_keys(v, depth + 1))]
    if isinstance(node, list):
        return [k for v in node for k in _all_keys(v, depth + 1)]
    return []


async def _body_keys(request: Request) -> list[str]:
    """A body that cannot be scanned is REFUSED, not skipped: skipping would let a client that
    names a tenant in a large or oddly typed body through without the 403 (invariant 18)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > _MAX_BODY_SCAN:
        raise HTTPException(413, "request body is too large")
    raw = await request.body()
    if not raw:
        return []
    if len(raw) > _MAX_BODY_SCAN:
        raise HTTPException(413, "request body is too large")
    if "json" not in request.headers.get("content-type", ""):
        raise HTTPException(415, "request bodies must be JSON")
    try:
        return _all_keys(json.loads(raw))
    except ValueError:
        return []  # malformed JSON is the schema validator's job to reject


@dataclass(frozen=True)
class Reviewer:
    """A signed-in agency user allowed to confirm that agency's level-2 content."""

    ctx: TenantContext
    name: str


async def _principal(request: Request) -> Principal:
    st = request.app.state.settings
    if not st.jwt_issuer or not st.jwks_url:
        raise HTTPException(503, "authentication is not configured")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "missing bearer token")
    try:
        return await verify_token(
            token, request.app.state.jwks, st.jwt_issuer, st.jwt_audience, st.jwt_leeway_seconds
        )
    except TokenRejected as exc:
        raise HTTPException(exc.status, exc.reason) from exc
    except JwksUnavailable as exc:  # fail closed: no keys we may trust, no access
        raise HTTPException(503, "the token issuer's keys are unavailable") from exc


async def _agency(request: Request) -> Principal:
    p = await _principal(request)
    if p.tenant is None:
        raise HTTPException(403, "this is a platform token; agency endpoints take agency tokens")
    names = [*request.query_params.keys(), *request.headers.keys(), *await _body_keys(request)]
    if _names_a_tenant(names):
        raise HTTPException(403, "the tenant is taken from the token, never from the request")
    return p


async def get_tenant_context(request: Request) -> TenantContext:
    tenant = (await _agency(request)).tenant
    assert tenant is not None  # an agency role always has one: parse_claims enforces it
    return tenant


async def get_reviewer(request: Request) -> Reviewer:
    """An `agency_reviewer` confirms its own tenant's level-2 content. The name written to the audit log
    is the token's `sub`, never anything from the request."""
    p = await _agency(request)
    if p.role != "agency_reviewer" or p.tenant is None:
        raise HTTPException(403, "this token may not review content")
    return Reviewer(p.tenant, p.sub)


async def _platform(request: Request, role: str) -> Principal:
    p = await _principal(request)
    if p.role != role:
        raise HTTPException(403, f"this endpoint takes a {role} token")
    return p


async def get_service(request: Request) -> Principal:
    return await _platform(request, "service")


async def get_fbspl_reviewer(request: Request) -> Principal:
    return await _platform(request, "fbspl_reviewer")
