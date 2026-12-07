"""Chunks with CONTROLLED vectors, so a retrieval test says exactly why a chunk should rank where
it does. Text is obviously synthetic. Every test gets its own embedding_version, so the shared
GLOBAL scope of other tests never reaches it."""

from typing import Any
from uuid import UUID, uuid4

from pydantic import SecretStr
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.search import Probe
from core.models.search import Filters
from tests.factories import make_carrier, make_chunk, make_document, make_source, make_tenant

DIM = 1024
CACHE_SECRET = "test-cache-token-secret-0123456789"  # not the JWT secret: two rotation schedules
GLOBAL = "GLOBAL"


def vec(weights: dict[int, float], dim: int = DIM) -> str:
    return "[" + ",".join(str(weights.get(i, 0.0)) for i in range(dim)) + "]"


def axis(i: int, dim: int = DIM) -> str:
    return vec({i: 1.0}, dim)


class World:
    """GLOBAL plus two agencies, each with a source and a document, under one fresh version."""

    def __init__(self, engines: Any, settings: Settings) -> None:
        self.engines = engines
        self.version = f"v{uuid4().hex[:10]}"
        self.settings = settings.model_copy(
            update={
                "embedding_version": self.version,
                "cache_token_secret": SecretStr(CACHE_SECRET),
            }
        )
        self.t: dict[str, str] = {}
        self.src: dict[str, tuple[UUID, UUID]] = {}
        self.carrier: UUID | None = None

    async def build(self) -> "World":
        async with plain_session(self.engines[DbRole.SERVICE]) as s:
            self.carrier = await make_carrier(s)
            for name in ("a", "b"):
                self.t[name] = await make_tenant(s)
            self.t["g"] = GLOBAL
            for name, tenant in self.t.items():
                source = await make_source(
                    s, tenant, "carrier_site" if name == "g" else "email", self.carrier
                )
                self.src[name] = (source, await make_document(s, tenant, source))
        return self

    async def add(  # noqa: PLR0913 - a test builder: every column a test may want to set, by name
        self, who: str, body: str, vector: str, *, mode: str = "explicit_inclusion",
        jurisdictions: tuple[str, ...] = ("US-TX",), class_codes: tuple[str, ...] = (),
        carrier: bool = True, page: int = 3,
    ) -> UUID:  # fmt: skip
        tenant, (source, doc) = self.t[who], self.src[who]
        is_global = tenant == GLOBAL
        scope = "expanded" if jurisdictions else "unknown"
        async with plain_session(self.engines[DbRole.SERVICE]) as s:
            chunk = await make_chunk(
                s, tenant, source, doc, text=body, page_start=page, mode=mode,
                jurisdictions=list(jurisdictions),
            )  # fmt: skip
            await s.execute(
                text(
                    "INSERT INTO vector_store (chunk_id, embedding_version, embedding_model, embedding,"
                    " tsv, tenant_id, jurisdictions, scope_resolution, jurisdiction_mode, carrier_id,"
                    " lob_codes, class_codes, authority_type, authority_rank, corpus_epoch,"
                    " chunk_state, source_confirmed) VALUES (:c, :v, 'test-model', CAST(:vec AS halfvec),"
                    " to_tsvector('english', :lex), :t, CAST(:j AS text[]), :sr, :mode, :car, '{}',"
                    " CAST(:cc AS text[]), :auth, :rank, 1, 'live', :conf)"
                ),
                {
                    "c": chunk, "v": self.version, "vec": vector, "lex": body.lower(), "t": tenant,
                    "j": list(jurisdictions), "sr": scope, "mode": mode,
                    "car": self.carrier if carrier else None, "cc": list(class_codes),
                    "auth": "carrier_published" if is_global else "carrier_to_agency",
                    "rank": 10 if is_global else 50,
                    "conf": not is_global,  # only level-2 content is ever "confirmed" (0015)
                },
            )  # fmt: skip
        return chunk

    def probe(self, q: str, vector: str, filters: Filters | None = None) -> Probe:
        return Probe(q, vector, filters or Filters(), self.version, DIM)
