"""Gate 3: the three-way diff of chunk hashes against the live ledger. Pure.

`absent` is a candidate set, never an action. Retirement is decided in retirement.py, over
independent crawls, after this module has proved the run is not a mass change.
"""

from collections import defaultdict
from collections.abc import Sequence

from core.models.ingest import Delta, DeltaConfig, HaltForReview, IncomingChunk, LiveChunk


def compute_delta(
    live: Sequence[LiveChunk], incoming: Sequence[IncomingChunk], cfg: DeltaConfig
) -> Delta:
    delta = diff_chunks(live, incoming)
    check_halt(delta, len(live), cfg)
    return delta


def diff_chunks(live: Sequence[LiveChunk], incoming: Sequence[IncomingChunk]) -> Delta:
    """The three-way diff alone, with no halt check: what a read-only re-derivation needs."""
    by_hash: dict[str, list[LiveChunk]] = defaultdict(list)
    for chunk in live:
        by_hash[chunk.chunk_hash].append(chunk)

    touched: list[tuple[LiveChunk, IncomingChunk]] = []
    unmatched: list[IncomingChunk] = []
    for new in incoming:
        if by_hash.get(new.chunk_hash):
            touched.append((by_hash[new.chunk_hash].pop(0), new))
        else:
            unmatched.append(new)

    leftover = {c.slot_key: c for group in by_hash.values() for c in group}
    replaced: list[tuple[LiveChunk, IncomingChunk]] = []
    to_embed: list[IncomingChunk] = []
    for new in unmatched:
        old = leftover.pop(new.slot_key, None)
        if old is None:
            to_embed.append(new)
        else:
            replaced.append((old, new))

    return Delta(tuple(to_embed), tuple(touched), tuple(replaced), tuple(leftover.values()))


def check_absence_halt(retiring: int, live_count: int, cfg: DeltaConfig) -> None:
    """The 30% rule for a confirming crawl of unchanged bytes, which has no delta to check_halt.
    `retiring` is how many pending absences this crawl would confirm (invariant 3). Same floor and
    the same release exemption as check_halt; the vanishing case cannot arise on unchanged bytes."""
    if not retiring or cfg.override_halt or live_count < cfg.halt_min_live_chunks:
        return
    if retiring / live_count > cfg.halt_fraction:
        raise HaltForReview(
            f"{retiring} of {live_count} live chunks would be retired by a confirming crawl "
            f"(limit {cfg.halt_fraction:.0%})",
            {"absent": retiring, "live": live_count},
        )


def check_halt(delta: Delta, live_count: int, cfg: DeltaConfig) -> None:
    """Replacements count too: a parser regression garbles text at unchanged paths.

    The minimum-count floor spares a tiny source from halting on a few edits, but never from
    VANISHING: when every live chunk is absent and none survives or is replaced, the document
    was almost certainly swapped for a login wall or error page. That would confirm itself on a
    second stable crawl, so it halts whatever the size. Only a re-baseline a person released after
    looking at it passes (`vanish_released`, ADR 0040 addendum); a crawl or an unreleased run never.
    """
    if live_count and len(delta.absent) == live_count and not cfg.vanish_released:
        raise HaltForReview(
            f"every one of {live_count} live chunks is absent from the new document",
            delta.counts() | {"live": live_count},
        )
    if cfg.override_halt or live_count < cfg.halt_min_live_chunks:
        return  # a release lifts ONLY this fraction check
    changed = len(delta.replaced) + len(delta.absent)
    if changed / live_count > cfg.halt_fraction:
        raise HaltForReview(
            f"{changed} of {live_count} live chunks would be retired or replaced "
            f"(limit {cfg.halt_fraction:.0%})",
            delta.counts() | {"live": live_count},
        )
