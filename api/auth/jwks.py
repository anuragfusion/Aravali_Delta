"""The issuer's public keys (ADR 0031). Aravali verifies and never signs, so only asymmetric keys are
ever loaded: a symmetric key in the set would let us mint tokens, and is ignored."""

import json
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import jwt

Fetch = Callable[[], Awaitable[Mapping[str, Any]]]
_KINDS = {"RSA": jwt.algorithms.RSAAlgorithm, "EC": jwt.algorithms.ECAlgorithm}


class UnknownKey(Exception):
    """No key with this `kid`: the token is not from the issuer, or its key was revoked."""

    status = 401


class JwksUnavailable(Exception):
    """The issuer's keys cannot be had and we hold none we may still trust: fail closed."""

    status = 503


class JwksCache:
    """A key set with a TTL. An unknown `kid` earns one refetch, but never more often than
    `min_refetch`, so a flood of junk tokens cannot make us hammer the issuer. While the issuer is down,
    keys we already hold are served for at most `max_stale`; an unknown `kid` is never accepted then."""

    def __init__(  # noqa: PLR0913 - five knobs, all settings
        self, fetch: Fetch, ttl: float, min_refetch: float, max_stale: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:  # fmt: skip
        self._fetch, self._ttl, self._min, self._max = fetch, ttl, min_refetch, max_stale
        self._clock = clock
        self._keys: dict[str, Any] = {}
        self._at: float | None = None  # when the keys were last fetched successfully
        self._tried: float | None = None  # when we last tried, successfully or not

    async def _refresh(self) -> None:
        self._tried = self._clock()
        try:
            doc = await self._fetch()
        except Exception as exc:  # the issuer is down or answered badly
            if self._at is None or self._clock() - self._at > self._max:
                raise JwksUnavailable("the issuer's keys cannot be fetched") from exc
            return  # keep serving what we hold, for a bounded time
        keys: dict[str, Any] = {}
        for jwk in doc.get("keys", []):
            kind, kid = _KINDS.get(str(jwk.get("kty"))), jwk.get("kid")
            if kind is not None and isinstance(kid, str):
                keys[kid] = kind.from_jwk(json.dumps(jwk))
        self._keys, self._at = keys, self._clock()

    def _due(self, gap: float) -> bool:
        return self._tried is None or self._clock() - self._tried >= gap

    async def key_for(self, kid: str) -> Any:
        if self._at is None or (self._clock() - self._at > self._ttl and self._due(self._min)):
            await self._refresh()
        if kid not in self._keys and self._due(self._min):
            await self._refresh()
        if self._at is not None and self._clock() - self._at > self._max:
            raise JwksUnavailable("the issuer's keys are too old to trust")
        if kid not in self._keys:
            raise UnknownKey(kid)
        return self._keys[kid]
