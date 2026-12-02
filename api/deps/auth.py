"""JWT to tenant context. The ONLY place tenant_id is derived (invariant 18).

The tenant comes from the validated token's claim and from nowhere else. A request that also
names a tenant in a query parameter, a header or a JSON body is refused with 403 rather than
ignored: ignoring it hides a client that believes it is choosing the tenant.
"""

import json

import jwt
from fastapi import HTTPException, Request

from core.models.context import TenantContext, TenantContextError

ALGORITHMS = ["HS256"]
TENANT_NAMES = {"tenant_id", "tenant", "x-tenant-id", "x-tenant"}
_MAX_BODY_SCAN = 64 * 1024


def _names_a_tenant(keys: list[str]) -> bool:
    return any(k.lower() in TENANT_NAMES for k in keys)


async def _body_keys(request: Request) -> list[str]:
    if "json" not in request.headers.get("content-type", ""):
        return []
    raw = await request.body()
    if not raw or len(raw) > _MAX_BODY_SCAN:
        return []
    try:
        body = json.loads(raw)
    except ValueError:
        return []  # malformed JSON is the schema validator's job to reject
    return list(body) if isinstance(body, dict) else []


def _decode(token: str, secret: str) -> dict[str, object]:
    try:
        return jwt.decode(token, secret, algorithms=ALGORITHMS, options={"require": ["exp"]})
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "invalid or expired token") from exc


async def get_tenant_context(request: Request) -> TenantContext:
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
        return TenantContext(str(claims.get("tenant_id", "")))
    except TenantContextError as exc:
        raise HTTPException(403, "the token does not carry an agency tenant") from exc
