"""The enrichment run's bookkeeping: only what the ledger does not hold is enriched (tiers 1 and 2, in
code). Moved from the retired tier-3 test file (ADR 0056), where it was counted in model calls; with no
model left it is checked on the chunks that come back. Chunk text is obviously synthetic."""

import pytest

from core.enrichment.reference import Context, Reference
from core.enrichment.run import Env, KnownHashes, enrich_all
from core.models.ingest import IncomingChunk
from tests.unit.test_jurisdictions import JURS

pytestmark = pytest.mark.unit


def chunks(n: int, text: str = "Synthetic text.") -> list[IncomingChunk]:
    return [
        IncomingChunk(
            chunk_hash=f"h{i}", slot_key=f"s{i}", stable_path=f"Doc > key:{i}",
            display_path=f"Doc {i}", ordinal=i, text=f"{text} Item {i}.", token_count=5,
            chunk_kind="prose", authority_type="carrier_published", page_start=1,
        )
        for i in range(n)
    ]  # fmt: skip


def env() -> Env:
    return Env(Reference(JURS), Context(country="US"))


def enriched(before: list[IncomingChunk], after: list[IncomingChunk]) -> list[int]:
    return [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]


async def test_a_42_chunk_document_with_one_changed_chunk_enriches_exactly_that_one() -> None:
    cs = chunks(42)
    out = await enrich_all(cs, KnownHashes(live={c.chunk_hash: 1 for c in cs[:41]}), env())
    assert enriched(cs, out) == [41] and out[41].jurisdiction_mode is not None


async def test_nothing_changed_enriches_nothing() -> None:
    cs = chunks(10)
    out = await enrich_all(cs, KnownHashes(live={c.chunk_hash: 1 for c in cs}), env())
    assert out == cs


async def test_a_chunk_quarantined_for_a_reason_a_retry_cannot_fix_is_not_redone() -> None:
    cs = chunks(3)
    out = await enrich_all(cs, KnownHashes(quarantined=frozenset({"h1"})), env())
    assert enriched(cs, out) == [0, 2]


async def test_a_chunk_with_no_citation_page_is_quarantined_not_left_null() -> None:
    bad = chunks(2)
    bad[0] = IncomingChunk(**{**bad[0].__dict__, "page_start": None})
    out = await enrich_all(bad, KnownHashes(), env())
    assert out[0].is_quarantined and "page_start" in str(out[0].quarantine_reason)
    assert not out[1].is_quarantined
