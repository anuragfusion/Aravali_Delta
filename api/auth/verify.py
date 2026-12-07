"""Verify an issuer-signed token (ADR 0031): signature against the issuer's public keys, `iss`, `aud`,
`exp`. Only RS256 and ES256: never HS256 (it would mean a secret Aravali could mint with) and never
`none`. The role rules are applied last, by `parse_claims`."""

import jwt

from api.auth.claims import Principal, TokenRejected, parse_claims
from api.auth.jwks import JwksCache, UnknownKey

ALGORITHMS = ["RS256", "ES256"]


async def verify_token(
    token: str, jwks: JwksCache, issuer: str, audience: str, leeway: int
) -> Principal:
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") not in ALGORITHMS or not isinstance(kid, str):
            raise TokenRejected("the token's algorithm or key id is not accepted", 401)
        key = await jwks.key_for(kid)
        claims = jwt.decode(
            token, key, algorithms=ALGORITHMS, issuer=issuer, audience=audience, leeway=leeway,
            options={"require": ["exp", "iss", "aud"]},
        )  # fmt: skip
    except (jwt.PyJWTError, UnknownKey) as exc:
        raise TokenRejected("invalid or expired token", 401) from exc
    return parse_claims(claims)
