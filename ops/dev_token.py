"""Mint a development API token (HS256) for a tenant, optionally creating the tenant row.

    uv run python -m ops.dev_token agy_demo --create

Dev only. Production tokens come from the real issuer (deferred); this uses JWT_SECRET.
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

import jwt

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.tenants import upsert_tenant
from core.models.context import TenantContext


async def _create(tenant_id: str) -> None:
    engine = create_engine(get_settings(), DbRole.SERVICE)
    async with plain_session(engine) as session:
        await upsert_tenant(session, tenant_id, f"dev {tenant_id}")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tenant_id")
    parser.add_argument("--create", action="store_true", help="also insert the tenant row")
    parser.add_argument("--hours", type=int, default=8)
    parser.add_argument(
        "--reviewer", metavar="NAME", help="make this a review-capable token for NAME"
    )
    args = parser.parse_args()
    TenantContext(args.tenant_id)  # refuses GLOBAL and malformed ids
    secret = get_settings().jwt_secret
    if secret is None:
        raise SystemExit("JWT_SECRET is not set")
    if args.create:
        asyncio.run(_create(args.tenant_id))
    exp = datetime.now(UTC) + timedelta(hours=args.hours)
    claims: dict[str, object] = {"tenant_id": args.tenant_id, "exp": exp}
    if args.reviewer:
        claims |= {"sub": args.reviewer, "role": "reviewer"}
    print(jwt.encode(claims, secret.get_secret_value(), "HS256"))


if __name__ == "__main__":
    main()
