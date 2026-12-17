"""What a reader matched is recorded per page. A page no reader matched is `none`, never `prose`:
`prose` is what the chunker emits when it understood nothing, so it cannot also mean "fine"
(ADR 0048). Only a person declares a source prose."""

import pytest

from core.chunking.shape import NONE, detect_shapes

pytestmark = pytest.mark.unit


def shapes(pages: list[int], matrices: set[int], class_list: int | None) -> list[tuple[int, str]]:
    found = {"matrix": matrices, "class_list": set() if class_list is None else {class_list}}
    return [(s.page, s.shape) for s in detect_shapes(pages, found)]


def test_a_page_no_reader_matched_is_none_never_prose() -> None:
    assert shapes([1, 2], set(), None) == [(1, NONE), (2, NONE)]
    assert "prose" not in {s for _, s in shapes([1, 2, 3], {2}, None)}


def test_a_page_with_a_matrix_is_a_matrix() -> None:
    assert shapes([1, 2, 3], {2}, None) == [(1, NONE), (2, "matrix"), (3, NONE)]


def test_a_class_list_page_is_a_class_list() -> None:
    assert shapes([1, 2], set(), 1) == [(1, "class_list"), (2, NONE)]


def test_a_page_two_readers_matched_reports_both_and_is_not_none() -> None:
    got = shapes([1], {1}, 1)
    assert sorted(got) == [(1, "class_list"), (1, "matrix")]


def test_a_document_with_no_pages_has_no_shapes() -> None:
    assert shapes([], set(), None) == []


def test_the_record_names_the_reader_that_matched() -> None:
    (s,) = detect_shapes([4], {"matrix": {4}})
    assert (s.shape, s.reader) == ("matrix", "matrix")
    (n,) = detect_shapes([4], {"matrix": set()})
    assert n.reader is None
