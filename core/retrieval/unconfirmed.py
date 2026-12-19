"""Text from guides that name no state, for the separate list of ADR 0059. The search can only ask for
chunks whose state is UNKNOWN, which is wider: enrichment also stores as unknown a chunk that names
states only to refuse them, or only in a note. Calling those "names no states" would be false, so they
are read again here and left out, as is every guide whose title names its states."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from core.db import AsyncEngine, tenant_session
from core.db.repositories.reference import fetch_reference
from core.db.repositories.search import fetch_carrier_countries, fetch_titled_sources
from core.enrichment.jurisdictions import find_hits
from core.models.context import TenantContext
from core.models.reference import Reference
from core.models.search import Hit
from core.retrieval.filters import reachable


@dataclass(frozen=True)
class Unconfirmed:
    """A chunk whose guide names no state, and the asked states it is NOT confirmed for."""

    hit: Hit
    not_established_for: tuple[str, ...]


@dataclass(frozen=True)
class Places:
    by_country: Mapping[str, tuple[str, ...]]  # the asked states within reach
    ref: Reference


async def fetch_places(engine: AsyncEngine, ctx: TenantContext, asked: tuple[str, ...]) -> Places:
    async with tenant_session(engine, ctx) as s:
        ref = await fetch_reference(s)
    reach = frozenset(ref.universe("US") + ref.universe("CA"))
    return Places(reachable(asked, reach), ref)


async def mark(
    engine: AsyncEngine, ctx: TenantContext, hits: tuple[Hit, ...], places: Places, k: int
) -> tuple[Unconfirmed, ...]:
    if not hits:
        return ()
    async with tenant_session(engine, ctx) as s:
        countries = await fetch_carrier_countries(s, [h.carrier_id for h in hits if h.carrier_id])
        titled = await fetch_titled_sources(s, [h.source_id for h in hits])
    return keep(hits, places, countries, titled, k)


def _lone_code(text: str, ref: Reference) -> bool:
    """ "WC not eligible: MI", "(excl FL)". The ingest reader skips a code on its own, because there a
    wrong state would be stored; here the cautious side is to leave the text out. It may also leave out
    "(MD, OD)", a doctor."""
    codes = "|".join(re.escape(j.code[3:]) for j in ref.jurisdictions)
    return (
        re.search(rf"(?:[:(]|\b[Ee]xcl\w*\.?|\b[Ee]xcept|\b[Ii]n)\s*(?:{codes})\b", text)
        is not None
    )


def keep(
    hits: Iterable[Hit], places: Places, countries: Mapping[UUID, str], titled: set[UUID], k: int
) -> tuple[Unconfirmed, ...]:
    """Pure. The best `k` that truly name no state, each with the asked states of its own country."""
    out: list[Unconfirmed] = []
    for h in hits:
        country = countries.get(h.carrier_id) if h.carrier_id else None
        states = places.by_country.get(country or "", ())
        if not states or h.source_id in titled:
            continue
        if not find_hits(h.text, places.ref, country) and not _lone_code(h.text, places.ref):
            out.append(Unconfirmed(h, states))
    return tuple(out[:k])
