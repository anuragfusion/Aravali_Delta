"""grid_rows wired into the reader run (ADR 0055, P4b B6). Synthetic geometry, fictitious labels
("Row one"), headers ("Column A"), wordings ("Meaning one") and codes ("code-a"): pure unit tests, no
fixture, no seed. Every level and code is a TEST value standing for a human confirmation."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from core.chunking.sections_schema import SectionsReading
from core.enrichment.confirmed_levels import level_table
from core.enrichment.grid_rows import CellConfig
from core.enrichment.read_document import ReadConfig
from core.enrichment.reader_ingest import ReaderGiven, llm_read_silent
from core.enrichment.sections_rows import Context
from core.models.blocks import Page, ParsedDocument, Word
from core.models.context import GLOBAL, CallScope
from core.models.ingest import IncomingChunk
from core.models.legend import StoredLegendEntry
from tests.unit.pdf_builders import word

SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
JOINED = "Column A Column B"  # the section's printed line: the joined column headers
RED, GREEN = "d13239", "41ad49"
SECTIONS = {"sections": [{"line_of_business": JOINED,
                          "classes": [{"label": "Row one"}, {"label": "Row two"}]}]}  # fmt: skip
LEGEND = {"legend": [{"mark": "•", "wording": w, "evidence": w}
                     for w in ("Meaning one", "Meaning two")]}  # fmt: skip


class Fake:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        kind = "sections" if schema is SectionsReading else "legend"
        self.calls.append(kind)
        return schema.model_validate(SECTIONS if kind == "sections" else LEGEND)


class Renders:
    def __init__(self) -> None:
        self.asked: list[list[int]] = []

    async def __call__(self, pages: list[int]) -> dict[int, bytes]:
        self.asked.append(pages)
        return {}


def grid_page() -> Page:
    """A key of two coloured bullets, two columns, two rows; Row two / Column B is empty."""
    words: list[Word] = [
        word("•", 20, 300, 5.0, colour=RED), word("Meaning one", 30, 300, 70.0),
        word("•", 120, 300, 5.0, colour=GREEN), word("Meaning two", 130, 300, 70.0),
        word("Column A", 185, 80, 30.0), word("Column B", 225, 80, 30.0),
        word("Row one", 40, 100, 50.0), word("Row two", 40, 120, 50.0),
        word("•", 198, 100, 5.0, colour=RED), word("•", 238, 100, 5.0, colour=GREEN),
        word("•", 198, 120, 5.0, colour=GREEN),
    ]  # fmt: skip
    return Page(1, 400.0, 600.0, tuple(words), ())


DOC = ParsedDocument((grid_page(),), "p", "1")
CHUNK = IncomingChunk(
    "h1", "slot-1", "p", "d", 1, f"{JOINED}\nRow one\nRow two", 3, "prose", "carrier_published",
    jurisdiction_mode="unknown", page_start=1,
)  # fmt: skip


def cfg(cells: bool = True, table: Any = None) -> ReadConfig:
    c = ReadConfig(SCOPE, "alias-test", Context(None, ()), sections_version="sections-v4",
                   cells=CellConfig(0.17, 0.02, None) if cells else None)  # fmt: skip
    return replace(c, table=table) if table is not None else c


async def run(cfg_: ReadConfig, codes: Any = None, stored: Any = None) -> Any:
    renders = Renders()
    out = await llm_read_silent(
        Fake(), DOC, [CHUNK], cfg_, ReaderGiven(stored or {}, codes or {}, renders)
    )  # type: ignore[arg-type]
    return out, renders


async def test_a_grid_class_takes_its_column_header_not_the_joined_line() -> None:
    out, _ = await run(cfg())
    c = out.counts
    assert (c["grid_cells"], c["grid_cell_hits"], c["grid_cells_empty"]) == (4, 3, 1)
    assert c["grid_rows_no_code"] == 3 and c["rows_no_code"] == 3  # the grid's, folded in
    assert c["grid_section_rows_dropped"] == 2 and c["grid_section_line_ignored"] == 1
    assert c["rows_verified"] == 3  # the two section rows under the joined line are gone
    lobs = [x.wording for x in out.legend if x.kind == "lob"]
    assert lobs == ["Column A", "Column B"]  # the headers, never the joined line
    assert out.sections[0].appetite == ()


async def test_a_code_confirmed_for_the_joined_line_writes_nothing_for_a_grid_class() -> None:
    out, _ = await run(cfg(), codes={(1, JOINED): ("code-joined",)})
    assert out.sections[0].appetite == () and out.counts["rows_written"] == 0


async def test_header_code_and_confirmed_wording_give_a_cell_row() -> None:
    now = datetime(2026, 12, 13, tzinfo=UTC)
    entry = StoredLegendEntry(UUID(int=1), UUID(int=99), 1, "legend", None, False, "Meaning one",
                              "Meaning one", "target", "anurag", now)  # fmt: skip
    out, _ = await run(cfg(table=level_table([entry], 0.9)), codes={(1, "Column A"): ("code-a",)})
    rows = out.sections[0].appetite
    assert [(r.class_label, r.lob_code, r.appetite) for r in rows] == [
        ("Row one", "code-a", "target"),
        ("Row two", "code-a", "unknown"),  # "Meaning two" has no confirmed entry
    ]
    assert {dict(r.reader)["level_source"] for r in rows} == {"cell", None}
    assert out.counts["rows_written"] == out.counts["grid_rows_written"] == 2


async def test_stored_replies_make_no_model_call_and_the_grid_page_is_still_rendered() -> None:
    first, renders = await run(cfg())
    assert renders.asked == [[1]]  # rendered once for the model, reused for the grid
    gw, again_renders = Fake(), Renders()
    again = await llm_read_silent(
        gw, DOC, [CHUNK], cfg(), ReaderGiven(first.new_halves, {}, again_renders)
    )  # type: ignore[arg-type]
    assert gw.calls == [] and again_renders.asked == [[1]]
    assert (again.counts, again.legend) == (first.counts, first.legend)


async def test_without_cell_config_the_grid_step_is_off() -> None:
    out, renders = await run(cfg(cells=False))
    assert "grid_cells" not in out.counts and renders.asked == [[1]]
    assert JOINED in [x.wording for x in out.legend if x.kind == "lob"]


async def test_the_run_counts_carry_every_unknown_reason_even_at_zero() -> None:
    out, _ = await run(cfg())
    for reason in ("unmeasurable_mark", "two_marks", "no_key_on_page", "ink_outside_band"):
        assert out.counts[f"grid_unknown_{reason}"] == 0, reason
    assert out.counts["grid_unknown"] == 0 and out.counts["grid_near_miss"] == 0
    assert out.counts["classes_verified_on_page"] == 0


def key_less(number: int, key: tuple[str, str] | None = None) -> Page:
    """The grid of grid_page() on another page, with no key printed (or the given key colours)."""
    first = grid_page()
    words = [w for w in first.words if w.box.y0 < 250]  # drop the key line
    if key is not None:
        words += [w for w in first.words if w.box.y0 >= 250 and w.text != "•"]
        words += [word("•", 20, 300, 5.0, colour=key[0]), word("•", 120, 300, 5.0, colour=key[1])]
    return Page(number, 400.0, 600.0, tuple(words), ())


def two_page_chunks() -> list[IncomingChunk]:
    return [CHUNK, replace(CHUNK, chunk_hash="h2", slot_key="slot-2", page_start=2)]


async def test_a_page_without_a_key_reads_its_cells_against_the_document_key() -> None:
    """Rule C (ADR 0055 B7): the key printed on page 1 is the key of page 2, which prints none."""
    doc = ParsedDocument((grid_page(), key_less(2)), "p", "1")
    renders = Renders()
    out = await llm_read_silent(Fake(), doc, two_page_chunks(), cfg(), ReaderGiven({}, {}, renders))  # type: ignore[arg-type]
    c = out.counts
    assert (c["grid_pages"], c["grid_cells"], c["grid_cell_hits"], c["grid_unknown"]) == (
        2,
        8,
        6,
        0,
    )
    assert c["grid_unknown_no_key_on_page"] == 0
    assert {k: v for k, v in c.items() if k.startswith("grid_key_refused_")} == {
        "grid_key_refused_no_mark_beside_wording": 0, "grid_key_refused_wording_has_no_words": 0,
        "grid_key_refused_mark_not_measured": 0, "grid_key_refused_repeated_key_disagrees": 0,
        "grid_key_refused_same_signature_two_wordings": 0,
    }  # fmt: skip


async def test_two_pages_printing_different_keys_are_a_conflict_and_no_cell_matches() -> None:
    """Rule C: the same wording beside another mark on page 2 is a second legend, a conflict: no key,
    so no cell matches a wording (a token mark is found only through a key: no grid is detected, as
    for a refused key on one page), and the conflict is counted with its reason."""
    doc = ParsedDocument((grid_page(), key_less(2, (GREEN, RED))), "p", "1")
    out = await llm_read_silent(
        Fake(), doc, two_page_chunks(), cfg(), ReaderGiven({}, {}, Renders())
    )  # type: ignore[arg-type]
    c = out.counts
    assert (c["grid_pages"], c["grid_cell_hits"], c["grid_rows_written"]) == (0, 0, 0)
    assert c["grid_key_refused_repeated_key_disagrees"] == 2
