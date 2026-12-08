"""Re-enrich and enrich-retry, the pure parts (ADR 0044). Re-baseline's sibling: both re-derive from the
bytes already stored. A re-baseline reads them with a NEW parser and keeps the enrichment; a re-enrich
reads them with the SAME parser and redoes the enrichment. So a re-enrich must first prove the reading
is the one the ledger holds, chunk for chunk; if it is not, the parser moved and a re-baseline comes
first. No IO here.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from core.models.ingest import IncomingChunk, LiveChunk, Versions


@dataclass(frozen=True)
class Matched:
    """Ledger rows paired with the index of their chunk in the re-reading."""

    live: tuple[tuple[LiveChunk, int], ...] = ()
    retry: tuple[tuple[LiveChunk, int], ...] = ()  # quarantined because enrichment failed
    # slot -> the live predecessor a retry would replace
    displaced: Mapping[str, LiveChunk] = field(default_factory=dict)


def _absent_here(c: LiveChunk, v: Versions) -> bool:
    """Already recorded absent under these versions: this reading not holding it is known."""
    seen_under = (c.absent_parser_version, c.absent_normaliser_version)
    return c.pending_retire_count > 0 and seen_under == (v.parser, v.normaliser)


def match(
    live: Sequence[LiveChunk],
    failed: Sequence[LiveChunk],
    stuck: frozenset[str],
    fresh: Sequence[IncomingChunk],
    versions: Versions,
) -> Matched | None:
    """None when the re-reading is not the ledger's (`<mode>_content_differs`). Every chunk read must be
    a live chunk at its slot, a failed enrichment at its slot, or quarantined for good; every live
    chunk must be read, or already recorded absent under these versions."""
    by_slot = {c.slot_key: c for c in live}
    attempts = {(c.slot_key, c.chunk_hash): c for c in sorted(failed, key=lambda c: c.revision)}
    pairs: list[tuple[LiveChunk, int]] = []
    retry: list[tuple[LiveChunk, int]] = []
    displaced: dict[str, LiveChunk] = {}
    for i, c in enumerate(fresh):
        held = by_slot.get(c.slot_key)
        if held is not None and held.chunk_hash == c.chunk_hash:
            pairs.append((held, i))
        elif (c.slot_key, c.chunk_hash) in attempts:
            retry.append((attempts[(c.slot_key, c.chunk_hash)], i))
            if held is not None:
                displaced[c.slot_key] = held
        elif c.chunk_hash not in stuck:
            return None
    read = {c.slot_key for c in fresh}
    if any(c.slot_key not in read and not _absent_here(c, versions) for c in live):
        return None
    return Matched(tuple(pairs), tuple(retry), displaced)


def refusal(  # noqa: PLR0913 - the facts a refusal is decided on, by name
    *,
    mode: str,
    status: str,
    latest_raw: str | None,
    raw: str,
    last: Versions | None,
    now: Versions,
) -> str | None:
    """The guards a re-baseline has, under this run's mode. The 30% halt is not here: it is decided on
    what the enrichment changed, after it ran (a retry is never halted: it retires nothing live)."""
    if status in ("halted", "disabled"):
        return f"{mode}_source_{status}"
    if latest_raw is None or last is None:
        return f"{mode}_no_document"
    if raw != latest_raw:
        return f"{mode}_bytes_changed"
    if (now.parser, now.normaliser) != (last.parser, last.normaliser):
        return f"{mode}_versions_differ"
    return None


def retry_delay(attempts: int, base: timedelta, max_attempts: int) -> timedelta | None:
    """The wait after the `attempts`-th failure: twice as long each time. None: a person looks at it."""
    if attempts >= max_attempts:
        return None
    factor: int = 2**attempts
    return base * factor
