"""The guide label in front of embedded chunks (ADR 0053): carrier and first-page title. Neutral words;
no appetite content."""

import pytest

from core.enrichment.embed import embedding_text
from core.enrichment.guide_label import TITLE_CHARS, guide_label, guide_title
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit


def chunk(display: str, page: int = 1, ordinal: int = 0, kind: str = "prose", **over: object) -> IncomingChunk:  # fmt: skip
    base = dict(
        chunk_hash=f"h{page}{display}{kind}", slot_key="s", stable_path=f"{display} > Text",
        display_path=display, ordinal=ordinal, text="body", token_count=1, chunk_kind=kind,
        authority_type="carrier_published", page_start=page,
    )  # fmt: skip
    return IncomingChunk(**(base | over))  # type: ignore[arg-type]


def test_the_title_is_the_first_prose_heading_in_reading_order() -> None:
    chunks = [chunk("Later heading", page=2), chunk("Guide title", page=1)]
    assert guide_title(chunks) == "Guide title"


def test_on_one_page_the_chunkers_order_decides_never_the_ordinal() -> None:
    # every chunk the chunker makes has ordinal 0, so the order it hands them over in is the only
    # reading order there is (ADR 0053, amended for e3)
    chunks = [chunk("Guide title", ordinal=5), chunk("Box heading", ordinal=0)]
    assert guide_title(chunks) == "Guide title"


def test_the_chunkers_names_for_no_heading_and_table_rows_are_skipped() -> None:
    chunks = [
        chunk("Document"),
        chunk("Row label", kind="table_row"),
        chunk("Repeated page text"),
        chunk("Guide title > Section"),
    ]
    assert guide_title(chunks) == "Guide title"


def test_a_long_title_is_cut_and_no_heading_gives_no_title() -> None:
    assert len(guide_title([chunk("x" * 200)])) == TITLE_CHARS
    assert guide_title([chunk("Document")]) == ""


def test_the_label_joins_what_is_known() -> None:
    assert guide_label("Carrier A", [chunk("Guide title")]) == "Carrier A | Guide title"
    assert guide_label(None, [chunk("Guide title")]) == "Guide title"
    assert guide_label("Carrier A", []) == "Carrier A"


def test_the_label_leads_the_embedded_text_and_an_empty_one_changes_nothing() -> None:
    assert embedding_text("Heading > Text", "body", "Carrier A | Guide") == "Carrier A | Guide\nHeading > Text\nbody"  # fmt: skip
    assert embedding_text("Heading > Text", "body") == "Heading > Text\nbody"
