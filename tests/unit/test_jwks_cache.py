"""Aravali verifies with the issuer's public keys and holds no signing key (ADR 0031). The cache decides
how stale a key set may be, when an unknown `kid` is worth another fetch, and what a revoked key does."""

import pytest

from api.auth.jwks import JwksCache, JwksUnavailable, UnknownKey
from tests.keys import EC_KID, RSA_KID, jwks

TTL, MIN_REFETCH, MAX_STALE = 600.0, 60.0, 3600.0


class Issuer:
    """A fake issuer endpoint and a fake clock, so time never depends on the machine."""

    def __init__(self, *kids):
        self.kids, self.calls, self.now, self.down = kids or (RSA_KID,), 0, 1000.0, False

    async def fetch(self):
        self.calls += 1
        if self.down:
            raise ConnectionError("issuer is down")
        return jwks(*self.kids)

    def cache(self):
        return JwksCache(self.fetch, TTL, MIN_REFETCH, MAX_STALE, lambda: self.now)


async def test_the_first_lookup_fetches_and_later_ones_inside_the_ttl_do_not():
    i = Issuer()
    c = i.cache()
    await c.key_for(RSA_KID)
    i.now += TTL - 1
    await c.key_for(RSA_KID)
    assert i.calls == 1


async def test_after_the_ttl_the_set_is_fetched_again():
    i = Issuer()
    c = i.cache()
    await c.key_for(RSA_KID)
    i.now += TTL + 1
    await c.key_for(RSA_KID)
    assert i.calls == 2


async def test_an_unknown_kid_triggers_one_refetch_and_a_rotated_key_is_found():
    i = Issuer(RSA_KID)
    c = i.cache()
    await c.key_for(RSA_KID)
    i.kids, i.now = (RSA_KID, EC_KID), i.now + MIN_REFETCH + 1
    assert await c.key_for(EC_KID) is not None
    assert i.calls == 2


async def test_unknown_kids_cannot_make_us_hammer_the_issuer():
    i = Issuer()
    c = i.cache()
    await c.key_for(RSA_KID)
    for _ in range(5):
        i.now += 1  # well under the minimum gap
        with pytest.raises(UnknownKey):
            await c.key_for("nope")
    assert i.calls == 1


async def test_a_revoked_key_is_refused_once_the_issuer_stops_listing_it():
    i = Issuer(RSA_KID, EC_KID)
    c = i.cache()
    await c.key_for(EC_KID)
    i.kids, i.now = (RSA_KID,), i.now + TTL + 1
    with pytest.raises(UnknownKey):
        await c.key_for(EC_KID)


async def test_no_cache_and_an_issuer_that_is_down_is_unavailable_not_open():
    i = Issuer()
    i.down = True
    with pytest.raises(JwksUnavailable):
        await i.cache().key_for(RSA_KID)


async def test_a_short_outage_serves_the_keys_we_already_hold_but_never_an_unknown_one():
    i = Issuer()
    c = i.cache()
    await c.key_for(RSA_KID)
    i.down, i.now = True, i.now + TTL + 1
    assert await c.key_for(RSA_KID) is not None
    with pytest.raises(UnknownKey):
        await c.key_for(EC_KID)


async def test_a_long_outage_stops_serving_stale_keys():
    i = Issuer()
    c = i.cache()
    await c.key_for(RSA_KID)
    i.down, i.now = True, i.now + MAX_STALE + 1
    with pytest.raises(JwksUnavailable):
        await c.key_for(RSA_KID)


async def test_a_key_of_a_type_we_do_not_verify_with_is_ignored():
    i = Issuer()
    c = JwksCache(lambda: _with_oct(i), TTL, MIN_REFETCH, MAX_STALE, lambda: i.now)
    with pytest.raises(UnknownKey):
        await c.key_for("shared")  # a symmetric key would let us mint tokens: never loaded


async def _with_oct(i):
    d = await i.fetch()
    d["keys"].append({"kty": "oct", "kid": "shared", "k": "c2VjcmV0", "alg": "HS256"})
    return d
