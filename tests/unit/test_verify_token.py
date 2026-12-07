"""verify_token: signature, iss, aud, exp and the algorithm allowlist (ADR 0031). Only RS256 and ES256;
never HS256 (Aravali must not be able to mint) and never `none`."""

import base64
import json
import time

import jwt
import pytest

from api.auth.claims import TokenRejected
from api.auth.jwks import JwksCache
from api.auth.verify import verify_token
from tests.keys import (
    EC_KID,
    RSA_KID,
    TEST_AUDIENCE,
    TEST_ISSUER,
    agency_claims,
    jwks,
    service_claims,
    sign,
)


async def fetch():
    return jwks()


def cache():
    return JwksCache(fetch, 600.0, 60.0, 3600.0)


async def verify(token, **kw):
    args = {"issuer": TEST_ISSUER, "audience": TEST_AUDIENCE, "leeway": 30} | kw
    return await verify_token(token, cache(), args["issuer"], args["audience"], args["leeway"])


async def rejected(token, status=401, **kw):
    with pytest.raises(TokenRejected) as e:
        await verify(token, **kw)
    assert e.value.status == status


@pytest.mark.parametrize("kid", [RSA_KID, EC_KID])
async def test_a_token_signed_by_the_issuer_is_verified_with_either_algorithm(kid):
    p = await verify(sign(agency_claims(), kid))
    assert (p.role, p.tenant.tenant_id) == ("agency_user", "agy_test")


async def test_a_service_token_has_no_tenant():
    assert (await verify(sign(service_claims()))).tenant is None


async def test_a_public_key_used_as_an_hmac_secret_is_refused():
    # the classic algorithm-confusion forgery: sign HS256 with the public key text
    forged = jwt.encode(
        agency_claims(), "-----BEGIN PUBLIC KEY----- anything", "HS256", headers={"kid": RSA_KID}
    )
    await rejected(forged)


async def test_the_none_algorithm_is_refused():
    await rejected(jwt.encode(agency_claims(), None, algorithm="none", headers={"kid": RSA_KID}))


def _b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def _un(part):
    return json.loads(base64.urlsafe_b64decode(part + "=="))


def edit(token, header=None, payload=None):
    """Change a signed token's header or payload WITHOUT re-signing: the signature must now fail."""
    h, p, s = token.split(".")
    hh, pp = _un(h), _un(p)
    for k, v in (header or {}).items():
        hh.pop(k, None) if v is None else hh.__setitem__(k, v)
    pp.update(payload or {})
    return ".".join([_b64(hh), _b64(pp), s])


async def test_a_token_with_no_kid_is_refused():
    await rejected(edit(sign(agency_claims()), header={"kid": None}))


async def test_an_unknown_kid_is_refused():
    await rejected(edit(sign(agency_claims()), header={"kid": "someone-elses"}))


async def test_a_tampered_payload_is_refused():
    await rejected(edit(sign(agency_claims()), payload={"tenant_id": "agy_other"}))


@pytest.mark.parametrize(
    "over",
    [
        {"iss": "https://evil.test"},
        {"iss": None},
        {"aud": "someone-else"},
        {"aud": None},
        {"exp": None},
    ],
)
async def test_wrong_or_missing_iss_aud_exp_is_refused(over):
    await rejected(sign(agency_claims(**over)))


async def test_a_list_audience_that_includes_ours_is_fine():
    assert (await verify(sign(agency_claims(aud=["aravali", "other"])))).role == "agency_user"


async def test_leeway_forgives_a_small_clock_skew_and_no_more():
    await verify(sign(agency_claims(exp=int(time.time()) - 10)))
    await rejected(sign(agency_claims(exp=int(time.time()) - 120)))


async def test_a_signed_token_that_breaks_the_role_rules_is_403_not_401():
    await rejected(sign(service_claims(tenant_id="agy_x")), status=403)
    await rejected(sign(agency_claims(tenant_id=None)), status=403)
