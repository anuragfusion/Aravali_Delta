"""One hash, two live rows: a key a document legitimately prints twice (docs/02-schema.md, `slot_key`:
"an occurrence counter when the same key legitimately appears twice"). The counter is in `slot_key`
only, never in the hash, so both copies hash alike.

The delta engine counts copies; enrichment and embedding must count them the same way. When the
ledger holds one live copy and the document now prints two, the second is new and must be enriched
and embedded, or it is quarantined `enrichment_missing` and the printed entry silently disappears.
Chunk text is obviously synthetic: these tests check bookkeeping, not appetite.
"""

from collections import Counter
from dataclasses import replace
from typing import Any

import pytest

from core.enrichment.embed import embed_new
from core.enrichment.run import KnownHashes, enrich_all, not_in_ledger
from tests.unit.test_classifier import Fake, chunks, env

pytestmark = pytest.mark.unit


def twice(n_other: int = 0) -> list[Any]:
    """`n_other` distinct chunks, then the same chunk at two slots (the occurrence counter)."""
    cs = chunks(n_other + 1)
    dup = cs[-1]
    return [*cs, replace(dup, slot_key=f"{dup.slot_key}|2", ordinal=dup.ordinal + 1)]


class Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def llm_embed(self, texts: list[str], scope: Any) -> list[list[float]]:
        self.texts += texts
        return [[0.0] for _ in texts]


def test_only_the_copies_beyond_the_ledgers_count_are_new() -> None:
    cs = twice(1)  # h0, h1, h1
    assert not_in_ledger(cs, KnownHashes(Counter({"h0": 1, "h1": 1}))) == [2]
    assert not_in_ledger(cs, KnownHashes(Counter({"h0": 1, "h1": 2}))) == []
    assert not_in_ledger(cs, KnownHashes()) == [0, 1, 2]


async def test_a_second_copy_of_a_live_hash_is_enriched() -> None:
    cs, gw = twice(), Fake()
    out = await enrich_all(cs, KnownHashes(Counter({"h0": 1})), env(gw))
    assert gw.calls == [1]  # the second copy only
    assert out[0] == cs[0] and out[1].jurisdiction_mode is not None


async def test_a_second_copy_of_a_live_hash_is_embedded() -> None:
    cs, gw = twice(), Fake()
    enriched = await enrich_all(cs, KnownHashes(Counter({"h0": 1})), env(gw))
    emb = Embedder()
    got = await embed_new(emb, enriched, KnownHashes(Counter({"h0": 1})), None, 20)
    assert set(got) == {"h0"} and len(emb.texts) == 1


async def test_copies_the_ledger_already_holds_are_not_redone() -> None:
    cs, gw, emb = twice(), Fake(), Embedder()
    known = KnownHashes(Counter({"h0": 2}))
    await enrich_all(cs, known, env(gw))
    assert gw.calls == [] and await embed_new(emb, cs, known, None, 20) == {}
