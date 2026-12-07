"""Throwaway signing keys for tests, generated in memory when the test run starts. Nothing here is a
secret and nothing is committed: Aravali itself never holds a signing key (ADR 0031), so only the tests
that play the issuer do."""

from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa

TEST_ISSUER = "https://auth.fbspl.test"
TEST_AUDIENCE = "aravali"
RSA_KID, EC_KID = "test-rsa-1", "test-ec-1"
_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_EC = ec.generate_private_key(ec.SECP256R1())
_PRIVATE = {RSA_KID: _RSA, EC_KID: _EC}
_ALG = {RSA_KID: "RS256", EC_KID: "ES256"}


def _jwk(kid: str) -> dict[str, Any]:
    import json

    k = jwt.algorithms.RSAAlgorithm if kid == RSA_KID else jwt.algorithms.ECAlgorithm
    return {
        **json.loads(k.to_jwk(_PRIVATE[kid].public_key())),
        "kid": kid,
        "alg": _ALG[kid],
        "use": "sig",
    }


def jwks(*kids: str) -> dict[str, Any]:
    """The issuer's public key set: public halves only."""
    return {"keys": [_jwk(k) for k in (kids or (RSA_KID, EC_KID))]}


def sign(claims: dict[str, Any], kid: str = RSA_KID, **header: Any) -> str:
    """Play the issuer: sign with a test key. `header={"kid": None}` drops the kid."""
    headers = {"kid": kid, **header}
    return jwt.encode(claims, _PRIVATE[kid], algorithm=_ALG[kid], headers=headers)


def agency_claims(tenant: str = "agy_test", /, **over: Any) -> dict[str, Any]:
    base = {
        "iss": TEST_ISSUER, "aud": TEST_AUDIENCE, "sub": "user-1", "role": "agency_user",
        "tenant_id": tenant, "exp": 4102444800, "iat": 1_700_000_000,
    }  # fmt: skip
    return {k: v for k, v in {**base, **over}.items() if v is not None}


def service_claims(**over: Any) -> dict[str, Any]:
    base = {
        "iss": TEST_ISSUER, "aud": TEST_AUDIENCE, "sub": "svc-1", "role": "service",
        "exp": 4102444800, "iat": 1_700_000_000,
    }  # fmt: skip
    return {k: v for k, v in {**base, **over}.items() if v is not None}
