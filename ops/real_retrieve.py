"""Real-data smoke test: the whole read path (embed, search, assemble, resolve) against the DEV database.

    EMBEDDING_MODEL=ollama/bge-m3 CACHE_TOKEN_SECRET=anything-long-and-random \\
      uv run python -m ops.real_retrieve "does CNA write dental offices for a BOP?" \\
        --carrier CNA --class-label "Dental offices and labs" --state US-TX [--lob BOP]

The first script that runs the pipeline on a real ingested document end to end: use it to see what a
producer would be told, and to debug a real ingest. It creates the dev tenant `agy_realtest` if missing.
Dev only. The embedding model must match the gateway's (ADR 0022), hence the override above.
"""

import argparse
import asyncio
from uuid import uuid4

import httpx
from sqlalchemy import text

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories.tenants import upsert_tenant
from core.models.context import TenantContext
from core.retrieval.scope import RetrievalDeps
from core.retrieve_all import RetrieveRequest, retrieve_resolved
from core.review import build_embedder

TENANT = "agy_realtest"


async def run(args: argparse.Namespace) -> None:
    s = get_settings()
    svc, api = create_engine(s, DbRole.SERVICE), create_engine(s, DbRole.API)
    async with plain_session(svc) as ses:
        await upsert_tenant(ses, TENANT, "real-data smoke test")
        carriers = [
            c for (c,) in await ses.execute(
                text("SELECT carrier_id FROM carriers WHERE name = :n"), {"n": args.carrier}
            )
        ] if args.carrier else []  # fmt: skip
    async with httpx.AsyncClient(timeout=60) as http:
        deps = RetrievalDeps(api, build_embedder(api, s, http).gateway, s)
        req = RetrieveRequest(
            args.query, tuple(args.state), tuple(carriers), tuple(args.lob), args.class_label
        )
        out = await retrieve_resolved(deps, TenantContext(TENANT), req, str(uuid4()))
    res = out.resolved.resolution
    print(f"chunks={len(out.result.hits)} basis={out.resolved.jurisdiction_basis} "
          f"skipped={res.skipped} truncated={res.truncated}")  # fmt: skip
    for h in out.result.hits[:5]:
        print(f"  chunk p{h.page_start} [{h.jurisdiction_mode}] {h.text[:100]!r}")
    for lob, m in res.by_lob.items():
        for r in m.results:
            gap = r.gap.code if r.gap else "-"
            print(f"  {lob} {r.jurisdiction} {r.carrier_id[:8]} fact={r.fact.state} gap={gap}")
    print("  carrier-level gaps:", [(g.code, g.key.jurisdiction, g.evidence) for g in res.gaps])
    await api.dispose()
    await svc.dispose()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("query")
    p.add_argument("--carrier", help="carrier name as in `carriers`")
    p.add_argument("--class-label")
    p.add_argument("--state", action="append", default=[])
    p.add_argument("--lob", action="append", default=[])
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
