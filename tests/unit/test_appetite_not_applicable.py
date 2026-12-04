"""`not_applicable`: the carrier said the line does not apply to the class (ADR 0028 decision 1).
It is not a gap (`unknown`) and not a refusal (`declined`)."""

import pytest

from core.enrichment.appetite_rows import map_cells
from core.models.appetite import Cell
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit


def one(carrier: str, meaning: str) -> str:
    c = Cell("Class-1", "BOP", meaning, f"Class-1 - BOP: {meaning}.", 1)
    chunk = IncomingChunk(
        chunk_hash="h", slot_key="s", stable_path="p", display_path="d", ordinal=0, text=c.text,
        token_count=1, chunk_kind="table_row", authority_type="carrier_published", cells=(c,),
    )  # fmt: skip
    (draft,), _ = map_cells(chunk, carrier)
    return draft.appetite


def test_a_line_that_does_not_apply_is_not_applicable() -> None:
    assert one("biBERK", "Not Applicable to Industry") == "not_applicable"


def test_ask_us_is_still_unknown_because_it_says_nothing() -> None:
    assert one("Chubb", "Contact your underwriter") == "unknown"


def test_the_other_words_are_unchanged() -> None:
    assert one("biBERK", "No") == "declined"
    assert one("biBERK", "Maybe") == "restricted"
