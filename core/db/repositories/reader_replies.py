"""Stored page-reader replies (ADR 0051). GLOBAL documents only; a stored reply is never overwritten.
It leaves the cache only through `delete_reader_reply_logged`, kept whole with who and why (0045)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_INSERT = text(
    """
    INSERT INTO reader_replies (raw_hash, page, reader, reader_version, reply)
    VALUES (:raw, :page, :reader, :version, CAST(:reply AS jsonb))
    ON CONFLICT DO NOTHING
    """
)
_DISCARD = text("SELECT discard_reader_reply(:raw, :page, :reader, :version, :by, :reason)")
_FETCH = text(
    "SELECT page, reader, reply FROM reader_replies"
    " WHERE raw_hash = :raw AND reader_version = :version"
)


async def fetch_reader_replies(
    session: AsyncSession, raw_hash: str, reader_version: str
) -> dict[tuple[int, str], dict[str, Any]]:
    rows = await session.execute(_FETCH, {"raw": raw_hash, "version": reader_version})
    return {(page, reader): reply for page, reader, reply in rows}


async def insert_reader_replies(
    session: AsyncSession,
    raw_hash: str,
    reader_version: str,
    replies: Mapping[tuple[int, str], Mapping[str, Any]],
) -> int:
    """Returns how many rows were new. A key already stored keeps its first reply (DO NOTHING)."""
    n = 0
    for (page, reader), reply in replies.items():
        params = {"raw": raw_hash, "page": page, "reader": reader, "version": reader_version}
        res = await session.execute(_INSERT, params | {"reply": json.dumps(reply)})
        n += int(getattr(res, "rowcount", 0) or 0)
    return n


async def fetch_reader_halves(
    session: AsyncSession, raw_hash: str, versions: Mapping[str, str]
) -> dict[tuple[int, str], dict[str, Any]]:
    """Each kind's stored halves under ITS version (kind -> version): the tables half has its own key
    (ADR 0058 D4). A half stored under another kind's version is never returned."""
    out: dict[tuple[int, str], dict[str, Any]] = {}
    for version in dict.fromkeys(versions.values()):
        got = await fetch_reader_replies(session, raw_hash, version)
        out |= {k: v for k, v in got.items() if versions.get(k[1]) == version}
    return out


async def insert_reader_halves(
    session: AsyncSession,
    raw_hash: str,
    versions: Mapping[str, str],
    halves: Mapping[tuple[int, str], Mapping[str, Any]],
) -> int:
    """Each half under its kind's version. A kind with no version is refused, never stored under a guess."""
    unknown = {k for _, k in halves} - set(versions)
    if unknown:
        raise ValueError(f"no reader version for {sorted(unknown)}")
    n = 0
    for version in dict.fromkeys(versions.values()):
        mine = {key: h for key, h in halves.items() if versions[key[1]] == version}
        n += await insert_reader_replies(session, raw_hash, version, mine) if mine else 0
    return n


@dataclass(frozen=True)
class Discard:
    raw_hash: str
    page: int
    reader: str  # 'sections', 'legend' or 'tables'
    reader_version: str
    by: str  # the person, typed; the CHECK refuses a blank one
    reason: str


async def delete_reader_reply_logged(session: AsyncSession, d: Discard) -> bool:
    """Moves one stored half into reader_reply_discards through the definer function (service role
    only). True if a row was moved; False if none was stored under that key."""
    params = {"raw": d.raw_hash, "page": d.page, "reader": d.reader, "version": d.reader_version}
    return bool(await session.scalar(_DISCARD, params | {"by": d.by, "reason": d.reason}))
