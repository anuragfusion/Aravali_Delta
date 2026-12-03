"""Chunk assembly: identity without ordinals, so one inserted row is one new chunk."""

from uuid import uuid4

import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import analyse
from core.hashing.delta import compute_delta
from core.models.ingest import DeltaConfig, LiveChunk
from tests.unit.pdf_builders import COLS, GREEN, Spec, doc, page

pytestmark = pytest.mark.unit
CFG = ChunkConfig("carrier_published")
DELTA = DeltaConfig(halt_fraction=0.30, halt_min_live_chunks=1000)  # isolate the diff from the halt


def chunks(rows: list[str]):  # type: ignore[no-untyped-def]
    marks = {(r, c): GREEN for r in range(len(rows)) for c in range(len(COLS))}
    d = doc(page(1, Spec(rows, COLS, marks)))
    return chunk_document(d, analyse(d), CFG)


def live(cs):  # type: ignore[no-untyped-def]
    return [LiveChunk(uuid4(), uuid4(), c.chunk_hash, c.slot_key, 1) for c in cs]


def test_inserting_a_row_at_the_top_of_a_200_row_table_is_exactly_one_new_row_chunk() -> None:
    rows = [f"Item {i:03d}" for i in range(200)]
    before = chunks(rows)
    after = chunks(["Item new", *rows])
    d = compute_delta(live(before), after, DELTA)
    new_rows = [c for c in d.to_embed if c.chunk_kind == "table_row"]
    assert len(new_rows) == 1 and new_rows[0].text.count("Item new") >= 1
    assert sum(1 for _, c in d.to_touch if c.chunk_kind == "table_row") == 200  # none re-hashed
    assert all(
        c.chunk_kind == "table_block" for _, c in d.replaced
    )  # only the table summary changes


def test_the_stable_path_has_no_row_number() -> None:
    for c in chunks(["Alpha", "Beta", "Gamma"]):
        if c.chunk_kind == "table_row":
            assert "key:" in c.stable_path and not any(
                ch.isdigit() for ch in c.stable_path.split("key:")[1]
            )


def test_a_repeated_row_key_gets_a_counter_in_the_slot_only() -> None:
    rows = [c for c in chunks(["Same", "Same", "Other"]) if c.chunk_kind == "table_row"]
    assert rows[0].stable_path == rows[1].stable_path
    assert rows[0].slot_key != rows[1].slot_key and len({c.slot_key for c in rows}) == 3


def test_each_row_chunk_holds_one_statement_per_populated_cell() -> None:
    row = next(c for c in chunks(["Alpha", "Beta"]) if c.chunk_kind == "table_row")
    assert [ln.split(":")[0].split(" - ")[-1] for ln in row.text.split("\n")[:3]] == COLS


def test_table_chunks_are_not_given_an_authority_or_a_jurisdiction_by_the_parser() -> None:
    c = next(c for c in chunks(["Alpha", "Beta"]) if c.chunk_kind == "table_row")
    assert c.authority_type == "carrier_published"  # passed in by the caller
    assert (
        c.jurisdiction_mode is None and c.jurisdictions == ()
    )  # Phase D decides, never the parser


def test_the_same_document_chunks_to_the_same_hashes() -> None:
    assert [c.chunk_hash for c in chunks(["A", "B"])] == [c.chunk_hash for c in chunks(["A", "B"])]
