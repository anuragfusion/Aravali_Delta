"""Which live documents an operator tool reads: the carriers' served sources, each with its live
document and the stored bytes its last writing run read. Used by the review, fact-check, re-baseline,
question and verdict tools.

These parts were in `ops/reading_report.py` on the shubham line and are copied as they were. That module's
word-accounting report needs chunker work left out of the merge, so it is not on this line; the module
was renamed for what it holds (owner, track B, 2026-12-31)."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from core.db import AsyncEngine, plain_session
from core.db.repositories.crawl import fetch_fetch_targets
from core.db.repositories.documents import fetch_global_source_carriers, fetch_latest_document
from core.db.repositories.reference import fetch_carrier_country, fetch_carrier_name
from core.db.repositories.runs import fetch_last_write
from core.db.repositories.sources import fetch_source
from core.models.ingest import SourceRow


@dataclass(frozen=True)
class Target:
    """One live document and the stored bytes its last writing run read."""

    carrier: str
    url: str
    source: SourceRow
    document_id: UUID
    object_key: str
    country: str | None


def file_name(url: str) -> str:
    return url.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or url


async def carrier_names(engine: AsyncEngine, named: str | None) -> list[str]:
    if named:
        return [named]
    async with plain_session(engine) as s:
        ids = sorted(set((await fetch_global_source_carriers(s)).values()))
        names = [await fetch_carrier_name(s, i) for i in ids]
    return sorted({n for n in names if n})


async def targets(
    engine: AsyncEngine, names: Sequence[str], url_contains: str
) -> tuple[list[Target], list[tuple[str, str]]]:
    """Sources that serve (active or degraded) with a live document and an `ok` run that wrote it."""
    found: list[Target] = []
    skipped: list[tuple[str, str]] = []
    async with plain_session(engine) as s:
        for name in names:
            for ft in await fetch_fetch_targets(s, name):
                if url_contains not in ft.url or not ft.has_document:
                    continue
                source = await fetch_source(s, ft.source_id)
                doc = await fetch_latest_document(s, ft.source_id)
                last = await fetch_last_write(s, ft.source_id)
                if source is None or doc is None or last is None:
                    skipped.append((ft.url, "no live document, or no ok run that wrote it"))
                    continue
                cid = source.carrier_id
                country = await fetch_carrier_country(s, cid) if cid else None
                found.append(
                    Target(name, ft.url, source, doc.document_id, last.object_key, country)
                )
    return found, skipped
