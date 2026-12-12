"""Stored page-reader replies (ADR 0051). GLOBAL documents only; a stored reply is never overwritten."""

import json
from collections.abc import Mapping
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
