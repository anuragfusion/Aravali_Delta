"""Reader schema v3 (owner approval 2026-12-10): a list of conditions is its own slot, so "What Good
Looks Like" is never counted as a list of classes. The model names; code verifies the words are on
the page and decides what kind of statement it is. Abstract words only (CLAUDE.md s.8)."""

from dataclasses import replace

import pytest

from core.chunking.reader_score import named_labels, score_page
from core.chunking.vision import SYSTEM, check_reading
from core.chunking.vision_schema import PROMPT_VERSION, PageReading, ReadList
from tests.unit.pdf_builders import word
from tests.unit.test_vision import PAGE

pytestmark = pytest.mark.unit
C_PAGE = replace(
    PAGE,
    words=PAGE.words
    + (word("Criteria Heading", 10, 80), word("Condition One", 10, 100), word("Condition Two", 10, 120)),
)  # fmt: skip


def conditions(heading: str, *items: str) -> PageReading:
    return PageReading(conditions=[ReadList(heading=heading, items=list(items))])


def test_a_v2_reply_without_conditions_still_validates() -> None:
    r = PageReading.model_validate({"legend": [], "tables": [], "lists": [], "uncertain": []})
    assert r.conditions == []


def test_a_condition_the_page_prints_is_a_condition_statement_with_its_heading() -> None:
    r = check_reading(conditions("Criteria Heading", "Condition One", "Condition Two"), C_PAGE)
    assert [(s.kind, s.text) for s in r.statements] == [
        ("condition", "Criteria Heading: Condition One."),
        ("condition", "Criteria Heading: Condition Two."),
    ]
    assert not r.rejected


def test_a_heading_or_item_the_page_does_not_print_is_rejected() -> None:
    r = check_reading(conditions("Invented Heading", "Condition One"), C_PAGE)
    assert r.statements == () and [x.reason for x in r.rejected] == ["heading is not on the page"]
    r = check_reading(conditions("Criteria Heading", "Condition One", "Condition 99"), C_PAGE)
    assert [s.text for s in r.statements] == ["Criteria Heading: Condition One."]
    assert [x.reason for x in r.rejected] == ["item is not on the page"]


def test_a_condition_is_never_a_listed_class_and_a_class_list_is_never_a_condition() -> None:
    reading = PageReading(
        lists=[ReadList(heading="Criteria Heading", items=["Condition One"])],
        conditions=[ReadList(heading="Criteria Heading", items=["Condition Two"])],
    )
    kinds = {s.row: s.kind for s in check_reading(reading, C_PAGE).statements}
    assert kinds == {"Condition One": "listed", "Condition Two": "condition"}


def test_conditions_are_not_counted_among_the_named_classes() -> None:
    reading = PageReading(
        lists=[ReadList(heading="Criteria Heading", items=["Condition One"])],
        conditions=[ReadList(heading="Criteria Heading", items=["Condition Two", "Condition 99"])],
    )
    assert named_labels(reading) == ["Condition One"]
    s = score_page(reading, C_PAGE)
    assert (s.named, s.verified, s.conditions) == (1, 1, 2)


def test_the_prompt_asks_for_conditions_and_the_version_says_v3() -> None:
    assert PROMPT_VERSION.startswith("v3") and '"conditions"' in SYSTEM
