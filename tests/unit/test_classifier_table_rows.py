"""A table row that carries cells gets its appetite from the table read, so it is not sent to tier 3
(ADR 0035). Prose, lists and blocks, and a table row with no cells, still are."""

from dataclasses import replace

import pytest

from core.enrichment.run import KnownHashes, enrich_all
from core.enrichment.tier3_classifier import is_classifiable
from core.models.appetite import Cell
from core.models.ingest import IncomingChunk
from tests.unit.test_classifier import Fake, chunks, env

pytestmark = pytest.mark.unit
CELL = Cell("Roofing", "GL", "Preferred", "Roofing - GL: Preferred.", 1)


def with_cells(c: IncomingChunk) -> IncomingChunk:
    return replace(c, cells=(CELL,))


def prose(c: IncomingChunk) -> IncomingChunk:
    return replace(c, chunk_kind="prose")


def test_only_a_table_row_with_cells_skips_the_classifier() -> None:
    plain = chunks(1)[0]
    assert is_classifiable(plain)  # a table row with no cells has no table read behind it
    assert not is_classifiable(with_cells(plain))
    assert is_classifiable(prose(with_cells(plain)))
    assert is_classifiable(replace(plain, chunk_kind="table_block"))


async def test_table_row_chunks_never_reach_the_classifier() -> None:
    cs, gw = [with_cells(c) for c in chunks(5)], Fake()
    await enrich_all(cs, KnownHashes(), env(gw))
    assert gw.calls == []


async def test_a_table_row_without_the_classifier_is_live_with_empty_tags() -> None:
    cs, gw = [with_cells(c) for c in chunks(2)], Fake()
    out = await enrich_all(cs, KnownHashes(), env(gw))
    for c in out:
        assert not c.is_quarantined or "classifier" not in (c.quarantine_reason or "")
        assert c.document_kind is None and c.conditionality is None
        assert "document_kind" not in c.provenance and "polarity" not in c.provenance


async def test_a_mixed_batch_sends_only_the_prose_and_tags_the_right_chunks() -> None:
    cs = chunks(5)
    cs = [with_cells(cs[0]), prose(cs[1]), with_cells(cs[2]), prose(cs[3]), with_cells(cs[4])]
    gw = Fake()
    out = await enrich_all(cs, KnownHashes(), env(gw))
    assert gw.calls == [2]
    assert [c.document_kind for c in out] == [None, "appetite", None, "appetite", None]


async def test_a_table_row_without_cells_is_still_classified() -> None:
    gw = Fake()
    out = await enrich_all(chunks(3), KnownHashes(), env(gw))
    assert gw.calls == [3] and all(c.document_kind == "appetite" for c in out)
