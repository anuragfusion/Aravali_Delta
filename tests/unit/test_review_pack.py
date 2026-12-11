"""The review pack's pure parts: which dry-run entries changed, how changes are grouped by page, and the
HTML a person reads. In-memory chunks with neutral text and fictitious ids; no database, no store."""

from dataclasses import replace
from uuid import uuid4

import pytest

from core.models.ingest import Delta, IncomingChunk, LiveChunk
from ops.review_pack import PageView, Side, changed, document_html, group_by_page, index_html

pytestmark = pytest.mark.unit


def new(text: str, page: int, path: str = "Heading") -> IncomingChunk:
    return IncomingChunk(
        f"h-{text}", f"s-{text}", f"{path} > Text", path, 0, text, 1, "prose", "carrier_published",
        page_start=page,
    )  # fmt: skip


def old(pending: int = 0) -> LiveChunk:
    return LiveChunk(uuid4(), uuid4(), "h-old", "s-old", 1, pending)


def test_a_dry_run_entry_changed_when_anything_goes_live_is_replaced_or_newly_absent() -> None:
    base = {"new": 0, "replaced": 0, "absent_new": 0, "absent_pending": 7, "quarantined": 3}
    assert not changed(base)
    assert all(changed(base | {k: 1}) for k in ("new", "replaced", "absent_new"))


def test_an_added_chunk_is_shown_after_on_its_own_page() -> None:
    [view] = group_by_page(Delta((new("Alpha", 2),), (), (), ()), {}, {}, current=False)
    assert view.page == 2 and view.before == [] and view.after == [Side("Heading", "Alpha", "new")]


def test_a_removed_chunk_is_shown_before_under_its_old_page_and_pending_ones_are_left_out() -> None:
    gone, leftover = old(), old(pending=1)
    d = Delta((), (), (), (gone, leftover))
    [view] = group_by_page(d, {gone.chunk_id: ("Heading", "Beta")}, {gone.chunk_id: 3}, False)
    assert view.page == 3 and view.before == [Side("Heading", "Beta", "removed")] and not view.after


def test_a_replaced_chunk_is_a_before_and_after_pair() -> None:
    was = old()
    d = Delta((), (), ((was, new("Gamma two", 1)),), ())
    [view] = group_by_page(d, {was.chunk_id: ("Heading", "Gamma one")}, {was.chunk_id: 1}, False)
    assert view.before == [Side("Heading", "Gamma one", "replaced")]
    assert view.after == [Side("Heading", "Gamma two", "replaced")]


def test_current_mode_lists_every_unchanged_chunk_and_hides_quarantined_ones() -> None:
    held = replace(new("Delta", 1), is_quarantined=True)
    d = Delta((held,), ((old(), new("Alpha", 1)), (old(), new("Beta", 2))), (), ())
    views = group_by_page(d, {}, {}, current=True)
    assert [(v.page, [s.text for s in v.after]) for v in views] == [(1, ["Alpha"]), (2, ["Beta"])]
    assert group_by_page(d, {}, {}, current=False) == []


def test_pages_are_in_order_with_an_unknown_page_last() -> None:
    d = Delta((new("A", 3), new("B", 1), replace(new("C", 1), page_start=None)), (), (), ())
    assert [v.page for v in group_by_page(d, {}, {}, False)] == [1, 3, None]


def test_the_html_escapes_text_and_shows_an_image_only_for_rendered_pages() -> None:
    views = [PageView(1, [], [Side("H <i>", "a <b>bold</b> claim", "new")]), PageView(2, [], [])]
    html = document_html("Carrier A · guide.pdf", {"new": 1}, views, {1: b"\x89PNG"})
    assert "&lt;b&gt;bold&lt;/b&gt;" in html and "<b>bold" not in html and "H &lt;i&gt;" in html
    assert html.count("data:image/png;base64,") == 1 and "not rendered" in html


def test_a_document_with_nothing_to_show_says_so() -> None:
    assert "No change" in document_html("Carrier A · guide.pdf", {}, [], {})


def test_the_index_links_every_document_with_its_counts() -> None:
    html = index_html([("a__guide.html", "Carrier A · guide.pdf", {"new": 2, "replaced": 1})])
    assert 'href="a__guide.html"' in html and "Carrier A · guide.pdf" in html and ">2<" in html
