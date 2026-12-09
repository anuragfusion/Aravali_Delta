"""The source list loader's reads and writes (ops/load_sources.py, global role)."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.ids import uuid7
from core.sources.registry import SourceSpec

GLOBAL = "GLOBAL"
META = (
    "program", "division", "expected_format", "crawl_frequency", "market", "market_raw",
    "lob_hint", "jurisdictions_hint", "source_note",
    "expected_shape", "expected_shape_note", "expected_shape_by", "expected_shape_at",
)  # fmt: skip


async def fetch_carrier_ids(session: AsyncSession, country: str) -> dict[str, list[UUID]]:
    """Every carrier by its name and by each alias. More than one id for a name is ambiguous: the
    loader refuses it rather than pick."""
    rows = await session.execute(
        text(
            "SELECT n, carrier_id FROM carriers, unnest(array_prepend(name, coalesce(aliases, '{}'))) n "
            "WHERE country = :c"
        ),
        {"c": country},
    )
    out: dict[str, list[UUID]] = {}
    for name, cid in rows:
        out.setdefault(name, []).append(UUID(str(cid)))
    return out


async def fetch_fragment_urls(session: AsyncSession, tenant_id: str) -> list[str]:
    """Sources still serving whose URL carries a fragment. The loader runs only when this is empty."""
    rows = await session.execute(
        text(
            "SELECT url FROM sources_registry WHERE tenant_id = :t AND status <> 'disabled' "
            "AND url LIKE '%#%' ORDER BY url"
        ),
        {"t": tenant_id},
    )
    return [r[0] for r in rows]


def _params(spec: SourceSpec) -> dict[str, object]:
    p = {k: getattr(spec, k) for k in META}
    p["market"] = list(spec.market) if spec.market else None
    p["jurisdictions_hint"] = list(spec.jurisdictions_hint) if spec.jurisdictions_hint else None
    return p


async def upsert_source_spec(
    session: AsyncSession, spec: SourceSpec, carrier_id: UUID | None
) -> tuple[UUID, bool]:
    """One GLOBAL source per URL without its fragment, among sources not disabled (migration 0029).
    An existing source gets its metadata only: etag, last_modified, last_crawled_at, status and
    consecutive_failures are the crawler's. A source under another carrier is refused, not moved."""
    found = (
        await session.execute(
            text(
                "SELECT source_id, carrier_id FROM sources_registry WHERE tenant_id = :t "
                "AND status <> 'disabled' AND split_part(url, '#', 1) = :u"
            ),
            {"t": GLOBAL, "u": spec.url},
        )
    ).first()
    p = _params(spec) | {"u": spec.url, "c": carrier_id}
    if found is not None:
        if found[1] is not None and found[1] != carrier_id:
            raise ValueError(
                f"{spec.url}: registered under carrier {found[1]}, the list says {spec.carrier}"
            )
        sets = ", ".join(f"{k} = :{k}" for k in META)
        await session.execute(
            text(f"UPDATE sources_registry SET {sets}, carrier_id = :c WHERE source_id = :s"),
            p | {"s": found[0]},
        )
        return UUID(str(found[0])), False
    sid = uuid7()
    await session.execute(
        text(
            f"INSERT INTO sources_registry (source_id, tenant_id, url, source_type, carrier_id, status, "
            f"{', '.join(META)}) VALUES (:s, :t, :u, 'carrier_site', :c, :st, "
            f"{', '.join(':' + k for k in META)})"
        ),
        p | {"s": sid, "t": GLOBAL, "st": "parked" if spec.is_parked else "active"},
    )
    return sid, True
