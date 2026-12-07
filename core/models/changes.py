"""Paging and query parsing shared by the Phase G2c read endpoints (documents, jobs, changes).

A cursor is opaque to the client: base64 of the last item's (timestamp, id). Lists are ordered by
that pair, oldest first, so a page boundary never skips or repeats an item.
"""

import base64
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

MAX_LIMIT = 200
DEFAULT_LIMIT = 50
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")  # a bare epoch such as 1700000000 never matches


class ReadRequestError(ValueError):
    """A request value that is well-formed HTTP but not valid here: a 400."""


class CursorError(ReadRequestError):
    pass


class SinceError(ReadRequestError):
    pass


Cursor = tuple[datetime, UUID]


def encode_cursor(at: datetime, key: UUID) -> str:
    raw = json.dumps([at.isoformat(), str(key)]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(value: str | None) -> Cursor | None:
    if not value:
        return None
    try:
        at, key = json.loads(base64.urlsafe_b64decode(value.encode()))
        return datetime.fromisoformat(at), UUID(key)
    except (ValueError, TypeError, KeyError):
        raise CursorError("the cursor is not one this service issued") from None


def parse_since(value: str) -> datetime:
    """An ISO 8601 timestamp; no timezone means UTC. A bare epoch is refused, not guessed at."""
    if not _ISO.match(value):
        raise SinceError("since must be an ISO 8601 timestamp, e.g. 2031-01-01T00:00:00Z")
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        raise SinceError("since must be an ISO 8601 timestamp") from None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Page:
    items: list[dict[str, Any]]
    next_cursor: str | None


def make_page(rows: list[dict[str, Any]], limit: int, at_key: str, id_key: str) -> Page:
    """`rows` were read with LIMIT limit+1: an extra row means there is another page."""
    items = rows[:limit]
    more = len(rows) > limit and bool(items)
    last = items[-1] if more else None
    return Page(items, None if last is None else encode_cursor(last[at_key], last[id_key]))


@dataclass(frozen=True)
class Listing:
    """Filters and paging common to the list endpoints. Not every list uses every filter."""

    source_id: UUID | None = None
    carrier_id: UUID | None = None
    tenant_id: str | None = None  # service callers only
    outcome: str | None = None
    cursor: str | None = None
    limit: int = DEFAULT_LIMIT


def parse_carrier_ids(value: str | None) -> list[UUID] | None:
    """`carrier_ids=a,b`: absent means every carrier the caller can see."""
    if not value:
        return None
    try:
        return [UUID(v.strip()) for v in value.split(",")]
    except ValueError:
        raise ReadRequestError("carrier_ids is a comma-separated list of carrier ids") from None
