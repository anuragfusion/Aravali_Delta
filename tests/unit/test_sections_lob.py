"""The printed line of business (owner ruling 2026-12-11): the model reports it as PRINTED TEXT, code
verifies it on the PAGE text (page-local), null is correct when it would have to be inferred. A line is
text, never a code. Fictitious words only."""

import hashlib
from pathlib import Path

import pytest

from core.chunking import read_page, sections_schema
from core.chunking.sections_schema import PROMPTS, SYSTEM, SYSTEM_V3, SectionsReading
from core.enrichment import legend_candidates, read_document, sections_rows
from core.enrichment.legend_candidates import lob_candidates
from core.enrichment.sections_rows import NO_LINE, NOT_ON_PAGE, Context, rows_from_reading
from core.models.ingest import IncomingChunk

pytestmark = pytest.mark.unit
V3_SHA256 = "cf9b7e87ea78fb42292a09a686188fce3ea070d8d9a7505616cd9756620240fb"
V3_FILE = Path(sections_schema.__file__).parent / "prompts" / "sections-v3.txt"
PAGE = "Line A\nClass A\nClass B\nOther Page Title"


def chunk(text: str = PAGE, page: int = 3) -> IncomingChunk:
    return IncomingChunk(
        "h", "s", "p", "d", 0, text, 1, "prose", "carrier_published", page_start=page
    )


def reading(*sections: dict) -> SectionsReading:
    return SectionsReading.model_validate({"sections": list(sections)})


def sec(lob: str | None, *classes: str) -> dict:
    return {
        "heading": None,
        "line_of_business": lob,
        "classes": [{"label": c} for c in classes],
    }


def ctx(*lobs: str, page_text: str = PAGE) -> Context:
    return Context("carrier-A", lobs, page_text)


def rows(r: SectionsReading, c: Context, ck: IncomingChunk | None = None):  # type: ignore[no-untyped-def]
    return rows_from_reading(r, ck or chunk(), {}, c, None)


def test_a_printed_line_on_the_page_is_kept_as_text_never_a_code() -> None:
    out = rows(reading(sec("Line A", "Class A")), ctx())
    (row,) = out.rows
    assert (row.lob_text, row.lob_source, row.draft.lob_code) == ("Line A", "section", "Line A")
    assert out.lobs == ("Line A",) and out.counts()["lob_named"] == 1


def test_a_line_not_on_this_page_is_unverified_and_gives_no_line() -> None:
    # "Other Page Title" is printed on ANOTHER page only: page-local, so it is not a line here
    out = rows(reading(sec("Other Page Title", "Class A")), ctx(page_text="Line A\nClass A"))
    assert out.rows == () and out.lobs == ()
    kinds = {(u.kind, u.reason) for u in out.unverified}
    assert ("line_of_business", NOT_ON_PAGE) in kinds and ("class", NO_LINE) in kinds
    assert out.counts()["lob_unverified"] == 1 and out.counts()["lob_named"] == 0


def test_a_null_line_gives_no_row_for_its_classes_with_reason_no_line_of_business() -> None:
    out = rows(reading(sec(None, "Class A")), ctx())
    assert out.rows == () and NO_LINE == "no_line_of_business"
    assert [(u.kind, u.reason) for u in out.unverified] == [("class", NO_LINE)]
    assert out.counts()["lob_null"] == 1 and out.counts()["lob_unverified"] == 0


def test_the_run_line_is_used_only_when_the_section_has_none() -> None:
    out = rows(reading(sec(None, "Class A"), sec("Line A", "Class B")), ctx("Run Line"))
    by = {r.draft.class_label: (r.draft.lob_code, r.lob_source) for r in out.rows}
    assert by == {"Class A": ("Run Line", "run"), "Class B": ("Line A", "section")}


def test_a_section_line_beats_the_run_line() -> None:
    out = rows(reading(sec("Line A", "Class A")), ctx("Run Line", "Run Two"))
    assert [(r.draft.lob_code, r.lob_source) for r in out.rows] == [("Line A", "section")]


def test_several_lines_printed_stay_one_printed_text() -> None:
    text = "Line A / Line B"
    out = rows(reading(sec(text, "Class A")), ctx(page_text=f"{text}\nClass A"))
    assert [r.draft.lob_code for r in out.rows] == [text] and out.lobs == (text,)


def test_the_line_is_verified_on_the_page_not_only_the_chunk() -> None:
    # the title sits in chunk A, the classes in chunk B of the same page
    chunk_b = chunk("Class A\nClass B")
    out = rows(reading(sec("Line A", "Class A", "Class B")), ctx(page_text=PAGE), chunk_b)
    assert [r.draft.lob_code for r in out.rows] == ["Line A", "Line A"]
    assert out.unverified == ()


def test_the_line_falls_back_to_the_chunk_text_when_no_page_text_is_given() -> None:
    ok = rows(reading(sec("Line A", "Class A")), ctx(page_text=""))
    assert len(ok.rows) == 1
    bad = rows(reading(sec("Nowhere", "Class A")), ctx(page_text=""))
    assert bad.rows == ()


def test_lob_candidates_are_built_in_code_from_verified_lines_only() -> None:
    r = reading(sec("Line A", "Class A"), sec("Made Up", "Class B"), sec("Line A", "Class B"))
    out = rows(r, ctx())
    cands = lob_candidates(out, 3)
    assert [(c.page, c.kind, c.mark, c.mark_is_hint, c.wording, c.evidence) for c in cands] == [
        (3, "lob", None, False, "Line A", "Line A")
    ]


def test_no_code_is_ever_invented() -> None:
    out = rows(reading(sec("Line A", "Class A")), ctx())
    d = out.rows[0]
    assert d.draft.lob_code == "Line A" and d.lob_source == "section"


def test_line_of_business_code_never_imports_wording() -> None:
    for mod in (legend_candidates, read_document, read_page):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "enrichment.wording" not in src and "lobs_named" not in src
    src = Path(sections_rows.__file__).read_text(encoding="utf-8")
    # the one pre-existing import is the unknown-confidence constant, never the line tables
    assert "LOBS" not in src and "LOB_NAMES" not in src and "lobs_named" not in src
    assert src.count("enrichment.wording") == 1 and "import UNKNOWN_CONFIDENCE" in src


def test_a_blank_line_is_null_and_lob_is_not_a_key() -> None:
    r = reading(sec("  ", "Class A"))
    assert r.sections[0].line_of_business is None
    with pytest.raises(ValueError):
        SectionsReading.model_validate({"sections": [{"LOB": "x"}]})


def test_v3_prompt_is_the_owners_file_verbatim() -> None:
    assert hashlib.sha256(V3_FILE.read_bytes()).hexdigest() == V3_SHA256
    assert SYSTEM_V3 == V3_FILE.read_text(encoding="utf-8")
    assert PROMPTS["sections-v2"] == SYSTEM and PROMPTS["sections-v3"] == SYSTEM_V3


def test_v3_prompt_says_null_is_correct_when_it_would_have_to_infer() -> None:
    assert "null` is the correct answer whenever you would have to infer it" in SYSTEM_V3


def test_v3_prompt_allows_line_of_business_and_not_lob_key() -> None:
    assert "`line_of_business`" in SYSTEM_V3 and "`LOB`" not in SYSTEM_V3


def test_the_default_prompt_is_still_v2() -> None:
    assert sections_schema.PROMPT_VERSION == "sections-v2" and "line_of_business" not in SYSTEM


def test_v3_prompt_keeps_a_qualified_label_and_also_emits_the_qualifier_as_a_row_condition() -> (
    None
):
    from core.chunking.sections_schema import SYSTEM_V3

    assert (
        "keep the label exactly as printed AND also emit the qualifier as a row_condition"
        in SYSTEM_V3
    )
    assert "The same words appearing in both is correct" in SYSTEM_V3


V4_SHA256 = "1b9bf5587d0d606269dac50cb5aa4d555335e825cedec6628f61e50199212877"


def test_v4_is_v3_plus_the_qualifier_example_and_changes_nothing_else() -> None:
    from core.chunking.sections_schema import PROMPT_VERSION_V4, SYSTEM_V4

    v4_file = V3_FILE.with_name("sections-v4.txt")
    assert hashlib.sha256(v4_file.read_bytes()).hexdigest() == V4_SHA256
    assert PROMPT_VERSION_V4 == "sections-v4" and PROMPTS["sections-v4"] == SYSTEM_V4
    v4_lines = SYSTEM_V4.splitlines()
    for line in SYSTEM_V3.splitlines():  # every v3 line is still in v4
        assert line in v4_lines
    assert "no row_condition for it" in SYSTEM_V4 and "Class A (qualifier text)" in SYSTEM_V4
    assert "TARGET" not in SYSTEM_V4 and "Farmowners" not in SYSTEM_V4.replace("Farmowners, ", "")


def test_the_default_prompt_is_still_v2_after_v4() -> None:
    from core.chunking.sections_schema import PROMPT_VERSION

    assert PROMPT_VERSION == "sections-v2"


V5_SHA256 = "cbf984ad46d53d9be1007aeeb3ae8676b873fdcf952d87efd1bb268579eb1510"


def test_v5_is_v4_plus_the_list_heading_rule_and_changes_nothing_else() -> None:
    """Owner ruling 2026-12-14 (ADR 0053 addendum A2): a class list under its own printed heading
    ("Prohibited Classes") takes that heading, not the page title or product name printed above it;
    the product name goes to `line_of_business`."""
    from core.chunking.sections_schema import PROMPT_VERSION_V5, SYSTEM_V4, SYSTEM_V5

    v5_file = V3_FILE.with_name("sections-v5.txt")
    assert hashlib.sha256(v5_file.read_bytes()).hexdigest() == V5_SHA256
    assert PROMPT_VERSION_V5 == "sections-v5" and PROMPTS["sections-v5"] == SYSTEM_V5
    v5_lines = SYSTEM_V5.splitlines()
    assert all(line in v5_lines for line in SYSTEM_V4.splitlines())  # every v4 line is still in v5
    added = [line for line in v5_lines if line not in SYSTEM_V4.splitlines()]
    assert len(added) == 4 and "that list heading IS the section's `heading`" in added[0]
    assert '"heading":"PROHIBITED CLASSES","line_of_business":"PRODUCT X"' in SYSTEM_V5


V6_SHA256 = "28b7d7bade79601e0373c0c499802aad44f78b7b12ec3fd4474656191111c755"


def test_v6_keeps_the_list_heading_rule_but_never_splits_a_table_by_column() -> None:
    """v5's "two such lists on one page are two sections" split grids into one section per column
    (measured 2026-12-14: two QBE grids, 138 rows to unknown); v6 says a table is one section."""
    from core.chunking.sections_schema import PROMPT_VERSION_V6, SYSTEM_V4, SYSTEM_V6

    v6_file = V3_FILE.with_name("sections-v6.txt")
    assert hashlib.sha256(v6_file.read_bytes()).hexdigest() == V6_SHA256
    assert PROMPT_VERSION_V6 == "sections-v6" and PROMPTS["sections-v6"] == SYSTEM_V6
    v6_lines = SYSTEM_V6.splitlines()
    assert all(line in v6_lines for line in SYSTEM_V4.splitlines())  # every v4 line is still in v6
    added = [line for line in v6_lines if line not in SYSTEM_V4.splitlines()]
    assert len(added) == 4 and "that list heading IS the section's `heading`" in added[0]
    assert "a table whose columns are lines of business is ONE section" in added[0]
    assert "Two such lists on one page are two sections" not in SYSTEM_V6


def test_the_ingest_reader_reads_with_v6() -> None:
    from core.config.settings import Settings

    assert Settings.model_fields["reader_sections_prompt"].default == "sections-v6"
