"""Which of a question's words the lexical arm searches (ADR 0058).

The lexical arm is the RECALL arm (docs/06): it must find candidates the dense arm ranks low. Asking for
every word of a natural question found nothing for most questions (the carrier's name, "appetite" and
"write" are rarely all in the one chunk that answers). Asking for any word let words found in most chunks
(the carrier's name and boilerplate in a long class list) outrank the rare words that decide, because
ts_rank_cd does not weigh a word by how rare it is. So the arm searches the question's INFORMATIVE words:
held by at least one searched chunk and by no more than a share of them. Pure; the statistics come from
the repository and are kept for a while, because reading them visits every chunk of the scope.
"""

import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

_PLAIN = re.compile(r"^[a-z0-9]+$")  # a lexeme that can be written into a tsquery as it is

StatsKey = tuple[str, str, UUID | None]  # (scope, embedding version, carrier or None for all)


@dataclass(frozen=True)
class WordStats:
    ndoc: Mapping[str, int]  # lexeme -> how many searched chunks hold it
    chunks: int  # how many chunks the counts were taken over


def informative(words: Sequence[str], stats: WordStats, share: float) -> list[str]:
    """The words that tell the searched chunks apart: held by at least one of them and by no more than
    `share` of them, plain letters and digits, each once, in the question's order. A word held by one
    chunk is always informative: in a small scope `share` of the chunks is less than one chunk."""
    limit = max(share * stats.chunks, 1.0)
    out: list[str] = []
    for w in words:
        n = stats.ndoc.get(w, 0)
        if w not in out and _PLAIN.match(w) and 0 < n <= limit:
            out.append(w)
    return out


class StatsCache:
    """Word statistics per (scope, version, carrier), kept `ttl` seconds. A count a few minutes old only
    moves a word across the share's line; it never lets a filter through (the filter is in the query)."""

    def __init__(self, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._clock = ttl, clock
        self._held: dict[StatsKey, tuple[float, WordStats]] = {}

    def get(self, key: StatsKey) -> WordStats | None:
        held = self._held.get(key)
        if held is None or self._clock() - held[0] > self._ttl:
            return None
        return held[1]

    def put(self, key: StatsKey, stats: WordStats) -> None:
        self._held[key] = (self._clock(), stats)
