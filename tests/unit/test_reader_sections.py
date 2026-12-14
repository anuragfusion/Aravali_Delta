"""Reader section chunks (ADR 0053): one `list` chunk per reader section with a verified class, its text
built ONLY from spans the code verified on the page, cited to its page; the reader's rows sit on it.
Fictitious words and codes only ("Widget Line", "code-A"): pure unit tests, no fixture, no seed."""

from typing import Any

from core.chunking.sections_schema import SectionsReading
from core.enrichment.read_document import ReadConfig
from core.enrichment.reader_ingest import ReaderGiven, closed, is_section_slot, llm_read_silent
from core.enrichment.sections_rows import Context
from core.models.blocks import BBox, Page, ParsedDocument, Word
from core.models.context import GLOBAL, CallScope
from core.models.ingest import IncomingChunk

SCOPE = CallScope(GLOBAL, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b")
LINE = "Widget Line"
TEXT = f"{LINE}\nClass A Yes\nUp to 5"


def _words() -> tuple[Word, ...]:
    return (
        Word("Widget", BBox(10, 10, 60, 20)), Word("Line", BBox(65, 10, 90, 20)),
        Word("Class", BBox(10, 30, 40, 40)), Word("A", BBox(45, 30, 50, 40)),
        Word("Yes", BBox(200, 30, 230, 40)),
        Word("Up", BBox(10, 50, 25, 60)), Word("to", BBox(30, 50, 40, 60)),
        Word("5", BBox(45, 50, 50, 60)),
    )  # fmt: skip


def doc() -> ParsedDocument:
    return ParsedDocument((Page(1, 600.0, 800.0, _words(), ()),), "p", "1")


def chunk(text: str = TEXT) -> IncomingChunk:
    return IncomingChunk(
        "h1", "Document > Text|1", "Document > Text", "Document", 0, text, 6, "prose",
        "carrier_published", jurisdiction_mode="unknown", page_start=1,
    )  # fmt: skip


def cfg() -> ReadConfig:
    return ReadConfig(SCOPE, "alias-test", Context("carrier-A", ()), row_tol=3.0,
                      sections_version="sections-v4")  # fmt: skip


class Fake:
    """Answers every sections read with `sections`, every legend read with no entry; counts calls."""

    def __init__(self, sections: list[dict[str, Any]]) -> None:
        self.sections, self.calls = sections, 0

    async def llm_extract_page(
        self, system: str, data: str, schema: Any, scope: Any, images: tuple[bytes, ...] = ()
    ) -> Any:
        self.calls += 1
        if schema is SectionsReading:
            return schema.model_validate({"sections": self.sections})
        return schema.model_validate({"legend": []})


async def _no_render(pages: list[int]) -> dict[int, bytes]:
    return {}


async def read(sections: list[dict[str, Any]], codes: Any = None) -> Any:
    given = ReaderGiven({}, codes or {}, _no_render)
    return await llm_read_silent(Fake(sections), doc(), [chunk()], cfg(), given)  # type: ignore[arg-type]


VERIFIED = {
    "line_of_business": LINE,
    "classes": [{"label": "Class A", "printed_status": "Yes"}],
    "conditions": [{"text": "Up to 5"}],
    "row_conditions": [{"class_label": "class a", "text": "Up to 5"}],
}
INVENTED = {
    "heading": "Gadget Heading",
    "line_of_business": LINE,
    "classes": [{"label": "Class A"}, {"label": "Class Q", "printed_status": "Yes"}],
    "conditions": [{"text": "Never printed here"}],
    "row_conditions": [{"class_label": "Class Q", "text": "Up to 5"}],
}


async def test_a_section_chunk_is_built_only_from_verified_spans_with_fixed_joiners() -> None:
    out = await read([VERIFIED])
    (sec,) = out.sections
    # the status is the PRINTED one, verified in the class's own row; a row condition prints its text
    # alone (once): which class it belongs to is the model's pairing, never measured
    assert sec.text == f"{LINE}\nClass A: Yes\nUp to 5"
    assert " — " not in sec.text


async def test_an_unverified_heading_class_condition_or_row_condition_never_reaches_the_chunk() -> (
    None
):
    out = await read([INVENTED])
    (sec,) = out.sections
    assert sec.text == f"{LINE}\nClass A"
    for invented in ("Gadget", "Class Q", "Never printed", "Up to 5", "Yes"):
        assert invented not in sec.text


async def test_a_section_with_no_verified_class_gives_no_chunk() -> None:
    out = await read([{"line_of_business": LINE, "classes": [{"label": "Class Q"}]}])
    assert out.sections == ()


async def test_a_section_with_no_printed_line_still_gives_a_chunk_but_no_row() -> None:
    out = await read([{"classes": [{"label": "Class A"}]}], codes={(1, LINE): ("code-A",)})
    (sec,) = out.sections
    assert sec.text == "Class A" and sec.appetite == ()


async def test_a_section_chunk_is_a_list_chunk_cited_to_its_page() -> None:
    (sec,) = (await read([VERIFIED])).sections
    assert (sec.chunk_kind, sec.page_start, sec.authority_type) == ("list", 1, "carrier_published")
    assert is_section_slot(sec.slot_key) and not is_section_slot(chunk().slot_key)
    assert not sec.is_quarantined


async def test_slot_keys_are_unique_per_document_and_stable_run_to_run() -> None:
    first = await read([VERIFIED, VERIFIED, INVENTED])
    again = await read([VERIFIED, VERIFIED, INVENTED])
    slots = [c.slot_key for c in first.sections]
    assert len(slots) == 3 == len(set(slots))
    assert [(c.chunk_hash, c.slot_key) for c in again.sections] == [
        (c.chunk_hash, c.slot_key) for c in first.sections
    ]


async def test_the_reader_rows_sit_on_the_section_chunk_and_the_prose_is_unchanged() -> None:
    out = await read([VERIFIED], codes={(1, LINE): ("code-A", "code-B")})
    (sec,) = out.sections
    assert [r.lob_code for r in sec.appetite] == ["code-A", "code-B"]
    assert out.chunks == [chunk()]
    assert out.counts["rows_verified"] == 1 and out.counts["rows_written"] == 2


async def test_a_confirmation_adds_rows_but_never_changes_the_chunk() -> None:
    (bare,) = (await read([VERIFIED])).sections
    (coded,) = (await read([VERIFIED], codes={(1, LINE): ("code-A",)})).sections
    assert bare.appetite == () and len(coded.appetite) == 1
    assert (coded.chunk_hash, coded.slot_key, coded.text) == (
        bare.chunk_hash,
        bare.slot_key,
        bare.text,
    )


def test_a_closed_gate_gives_no_section_chunk() -> None:
    assert closed([chunk()]).sections == ()


async def test_a_section_prints_only_its_own_verified_heading_and_line_never_a_neighbours() -> None:
    """Two sections on one page: A's heading and line are printed, B's are not. B's chunk must not
    carry B's unverified heading or line because A's verified on the same page."""
    head = (Word("Heading-A", BBox(10, 0, 80, 8)),)
    page = ParsedDocument((Page(1, 600.0, 800.0, head + _words(), ()),), "p", "1")
    a = {"heading": "Heading-A", "line_of_business": LINE, "classes": [{"label": "Class A"}]}
    b = {
        "heading": "Heading-B",
        "line_of_business": "Gizmo Line",
        "classes": [{"label": "Class A"}],
    }
    given = ReaderGiven({}, {}, _no_render)
    one = chunk(f"Heading-A\n{TEXT}")
    out = await llm_read_silent(Fake([a, b]), page, [one], cfg(), given)  # type: ignore[arg-type]
    sec_a, sec_b = out.sections
    assert "Heading-A" in sec_a.text and LINE in sec_a.text
    assert "Heading-B" not in sec_b.text and "Gizmo Line" not in sec_b.text
    assert sec_b.text == "Class A"
