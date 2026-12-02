"""JWT to tenant context. The ONLY place tenant_id is derived (invariant 18).

The tenant comes from the validated token's claim and from nowhere else. A request that also
names a tenant in a query parameter, a header or a JSON body is refused with 403 rather than
ignored: ignoring it hides a client that believes it is choosing the tenant.
"""

import json
from dataclasses import dataclass

import jwt
from fastapi import HTTPException, Request

from core.models.context import TenantContext, TenantContextError

ALGORITHMS = ["HS256"]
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


def _decode(token: str, secret: str) -> dict[str, object]:
    try:
        return jwt.decode(token, secret, algorithms=ALGORITHMS, options={"require": ["exp"]})
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "invalid or expired token") from exc


@dataclass(frozen=True)
class Reviewer:
    """A signed-in agency user allowed to confirm that agency's level-2 content."""

    ctx: TenantContext
    name: str


async def _authenticate(request: Request) -> tuple[dict[str, object], TenantContext]:
    secret = request.app.state.settings.jwt_secret
    if secret is None or not secret.get_secret_value():
        raise HTTPException(503, "authentication is not configured")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "missing bearer token")
    claims = _decode(token, secret.get_secret_value())
    names = [*request.query_params.keys(), *request.headers.keys(), *await _body_keys(request)]
    if _names_a_tenant(names):
        raise HTTPException(403, "the tenant is taken from the token, never from the request")
    try:
        return claims, TenantContext(str(claims.get("tenant_id", "")))
    except TenantContextError as exc:
        raise HTTPException(403, "the token does not carry an agency tenant") from exc


async def get_tenant_context(request: Request) -> TenantContext:
    return (await _authenticate(request))[1]


async def get_reviewer(request: Request) -> Reviewer:
    """The token must say who the user is (`sub`) and that they may review (`role`). The reviewer
    name written to the audit log comes from the token, never from the request."""
    claims, ctx = await _authenticate(request)
    name = str(claims.get("sub", "")).strip()
    if claims.get("role") != "reviewer" or not name:
        raise HTTPException(403, "this token may not review content")
    return Reviewer(ctx, name)
