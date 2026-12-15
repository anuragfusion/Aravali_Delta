"""Carry-forward of confirmations to a reissued document (ADR 0050 addendum). PURE: no IO, no model.

A reissued guide is a new document and starts with no confirmation. This finds the new entries whose
(kind, mark, wording) a named human already confirmed on an older revision of the SAME source, so he can
confirm them again in one command. It is a proposal: it never sets a level or a code, and ingest never
calls it. A changed wording, a confirmed-differently wording and a heading get no proposal.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from core.enrichment.wording import norm
from core.models.legend import StoredLegendEntry

CARRIED_KINDS = ("legend", "lob")  # a heading's level belongs to its own page: stays manual


@dataclass(frozen=True)
class Known:
    """What a person confirmed on an older revision: one level, or the sorted lob codes."""

    kind: str
    mark: str | None
    wording: str
    values: tuple[str, ...]
    confirmed_by: str
    confirmed_at: datetime


@dataclass(frozen=True)
class Proposal:
    entry_id: UUID
    kind: str
    wording: str
    values: tuple[str, ...]
    confirmed_by: str
    confirmed_at: datetime


def _key(kind: str, mark: str | None, wording: str) -> tuple[str, str | None, str]:
    return (kind, mark, norm(wording))


def propose(old: Sequence[Known], new: Sequence[StoredLegendEntry]) -> list[Proposal]:
    """One proposal per unconfirmed new entry whose key was confirmed, always to the same value."""
    seen: dict[tuple[str, str | None, str], list[Known]] = {}
    for k in old:
        if k.kind in CARRIED_KINDS:
            seen.setdefault(_key(k.kind, k.mark, k.wording), []).append(k)
    out: list[Proposal] = []
    for e in new:
        hits = seen.get(_key(e.kind, e.mark, e.wording))
        if e.confirmed_by is not None or not hits:
            continue
        if len({tuple(sorted(h.values)) for h in hits}) != 1:
            continue  # the old confirmations disagree: a person looks again
        last = max(hits, key=lambda h: h.confirmed_at)
        out.append(Proposal(e.entry_id, e.kind, e.wording, tuple(sorted(last.values)),
                            last.confirmed_by, last.confirmed_at))  # fmt: skip
    return out
