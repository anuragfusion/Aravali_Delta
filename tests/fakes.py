"""A stateful stand-in for the LiteLLM proxy's model-admin and chat endpoints.

It records what was registered (so tests can assert a key reached it and was later removed) and
fails on demand. A key beginning with "bad" is rejected by the "provider" at the test call.
"""

import json
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI

from api.auth.jwks import JwksCache
from api.main import create_app
from core.config.settings import Settings
from tests.keys import TEST_ISSUER, agency_claims, jwks, service_claims, sign


class FakeLitellm:
    def __init__(self) -> None:
        self.models: dict[str, dict[str, Any]] = {}  # model_id -> params (incl. model_name)
        self.fail_delete = False
        self.fail_register = False
        self.calls: list[tuple[str, str]] = []
        self.embed_calls: list[int] = []
        self.fail_embed = False
        self.embed_dim = 1024

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def aliases(self) -> set[str]:
        return {m["model_name"] for m in self.models.values()}

    def handler(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        body = json.loads(req.content) if req.content else {}
        self.calls.append((req.method, path))
        if path == "/model/new":
            return self._new(body)
        if path == "/model/delete":
            return self._delete(body)
        if path == "/v1/chat/completions":
            return self._chat(body)
        if path == "/v1/embeddings":
            return self._embed(body)
        if path == "/jwks.json":  # the issuer's public keys, as FBSPL's auth service would publish
            return httpx.Response(200, json=jwks())
        return httpx.Response(404, json={"error": "unknown"})

    def _new(self, body: dict[str, Any]) -> httpx.Response:
        if self.fail_register:
            return httpx.Response(500, text="boom")
        model_id = str(uuid4())
        self.models[model_id] = {"model_name": body["model_name"], **body["litellm_params"]}
        return httpx.Response(200, json={"model_id": model_id})

    def _delete(self, body: dict[str, Any]) -> httpx.Response:
        if self.fail_delete:
            return httpx.Response(500, text="boom")
        if self.models.pop(body["id"], None) is None:
            return httpx.Response(400, json={"error": "Model not found"})
        return httpx.Response(200, json={"message": "deleted"})

    def _embed(self, body: dict[str, Any]) -> httpx.Response:
        """One vector per input, as many dimensions as the settings say (the gateway checks)."""
        self.embed_calls.append(len(body["input"]))
        if self.fail_embed:
            return httpx.Response(500, text="embedding provider down")
        dim = self.embed_dim
        data = [{"embedding": [0.01 * (i + 1)] * dim} for i, _ in enumerate(body["input"])]
        return httpx.Response(
            200, json={"data": data, "model": "embed", "usage": {"prompt_tokens": 3}}
        )

    def _chat(self, body: dict[str, Any]) -> httpx.Response:
        for params in self.models.values():
            if params["model_name"] == body["model"]:
                if str(params["api_key"]).startswith("bad"):
                    return httpx.Response(
                        401, json={"error": {"code": "401", "message": "bad key"}}
                    )
                return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        return httpx.Response(404, json={"error": {"code": "404", "message": "no such model"}})


ISSUER_JWKS_URL = "http://issuer.test/jwks.json"


def make_app(settings: Settings, fake: FakeLitellm) -> FastAPI:
    """The app with token verification pointed at the fake issuer (its public keys only)."""
    cfg = settings.model_copy(update={"jwt_issuer": TEST_ISSUER, "jwks_url": ISSUER_JWKS_URL})
    app = create_app(cfg)
    app.state.http = fake.client()
    return app


def token_for(settings: Settings, tenant_id: str, /, **claims: Any) -> str:
    """An agency token signed by the test issuer. `settings` is kept so callers need not change; a
    claim set to None is dropped (to test a missing claim)."""
    return sign(agency_claims(tenant_id, **claims))


def trust_test_issuer(app: FastAPI) -> FastAPI:
    """For an app that keeps its REAL http client (live tests): trust the test issuer's public keys."""

    async def fetch() -> dict[str, Any]:
        return jwks()

    app.state.settings = app.state.settings.model_copy(
        update={"jwt_issuer": TEST_ISSUER, "jwks_url": ISSUER_JWKS_URL}
    )
    app.state.jwks = JwksCache(fetch, 600.0, 60.0, 3600.0)
    return app


def service_token(**claims: Any) -> str:
    return sign(service_claims(**claims))
