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

    delta = Delta(tuple(to_embed), tuple(touched), tuple(replaced), tuple(leftover.values()))
    _check_halt(delta, len(live), cfg)
    return delta


def _check_halt(delta: Delta, live_count: int, cfg: DeltaConfig) -> None:
    """Replacements count too: a parser regression garbles text at unchanged paths."""
    if live_count < cfg.halt_min_live_chunks:
        return
    changed = len(delta.replaced) + len(delta.absent)
    if changed / live_count > cfg.halt_fraction:
        raise HaltForReview(
            f"{changed} of {live_count} live chunks would be retired or replaced "
            f"(limit {cfg.halt_fraction:.0%})",
            delta.counts() | {"live": live_count},
        )
