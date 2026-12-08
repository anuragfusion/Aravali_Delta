"""Development tokens, signed with a LOCAL dev keypair that stands in for FBSPL's auth service (ADR 0031).

    uv run python -m ops.dev_token keygen                 # once: writes .dev/jwt_private.pem + .dev/jwks.json
    python -m http.server -d .dev 8099                    # serves the PUBLIC keys at /jwks.json
    # then set JWT_ISSUER=https://dev.issuer.local and JWKS_URL=http://localhost:8099/jwks.json
    uv run python -m ops.dev_token agency agy_demo --create [--reviewer NAME]
    uv run python -m ops.dev_token service | fbspl-reviewer NAME

Dev only. The private key never leaves `.dev/` (git-ignored) and is never read by Aravali: it only
verifies, with the public half. Production tokens come from the real issuer.

THIS IS A DEV-ONLY STAND-IN. In production the issuer is FBSPL's auth service and Aravali never holds
a signing key (ADR 0031). If this local JWKS server or `.dev/` ever becomes a production config path,
that decision is reversed: Aravali would be trusting keys it can mint for itself.

Inside Docker the API reaches the host's JWKS server at http://host.docker.internal:8099/jwks.json.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.tenants import upsert_tenant
from core.models.context import TenantContext

DEV_DIR = Path(".dev")
KID = "dev-1"


async def _create(tenant_id: str) -> None:
    engine = create_engine(get_settings(), DbRole.SERVICE)
    async with plain_session(engine) as session:
        await upsert_tenant(session, tenant_id, f"dev {tenant_id}")
    await engine.dispose()


def _keygen() -> None:
    DEV_DIR.mkdir(exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (DEV_DIR / "jwt_private.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwks = {"keys": [{**jwk, "kid": KID, "alg": "RS256", "use": "sig"}]}
    (DEV_DIR / "jwks.json").write_text(json.dumps(jwks, indent=2))
    print(f"wrote {DEV_DIR}/jwt_private.pem and {DEV_DIR}/jwks.json")


def _mint(role: str, sub: str, tenant_id: str | None, hours: int) -> str:
    s = get_settings()
    if not s.jwt_issuer:
        raise SystemExit("JWT_ISSUER is not set")
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": s.jwt_issuer, "aud": s.jwt_audience, "sub": sub, "role": role,
        "iat": now, "exp": now + timedelta(hours=hours),
    }  # fmt: skip
    if tenant_id:
        claims["tenant_id"] = tenant_id
    private = (DEV_DIR / "jwt_private.pem").read_bytes()
    return jwt.encode(claims, private, "RS256", headers={"kid": KID})


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen")
    a = sub.add_parser("agency")
    a.add_argument("tenant_id")
    a.add_argument("--create", action="store_true", help="also insert the tenant row")
    a.add_argument("--reviewer", metavar="NAME", help="an agency_reviewer token for NAME")
    sub.add_parser("service")
    # The reviewer is a named person: the audit log records who approved a release, never a default
    # and never automation (owner ruling 2026-12-08).
    sub.add_parser("fbspl-reviewer").add_argument("name", help="the person deciding, e.g. anurag")
    p.add_argument("--hours", type=int, default=8)
    args = p.parse_args()
    if args.cmd == "keygen":
        _keygen()
    elif args.cmd == "agency":
        TenantContext(args.tenant_id)  # refuses GLOBAL and malformed ids
        if args.create:
            asyncio.run(_create(args.tenant_id))
        role = "agency_reviewer" if args.reviewer else "agency_user"
        print(_mint(role, args.reviewer or "dev-user", args.tenant_id, args.hours))
    elif args.cmd == "fbspl-reviewer":
        print(_mint("fbspl_reviewer", args.name, None, args.hours))
    else:
        print(_mint("service", "dev-service", None, args.hours))


if __name__ == "__main__":
    main()
