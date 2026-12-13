"""Grouping the confirm queue (ADR 0054). Synthetic wordings and carriers only."""

from dataclasses import replace
from uuid import UUID

from core.models.legend import QueueEntry
from ops.legend_queue import group_key, groups, render, select_group


def qe(n: int, wording: str, carrier: str | None = "carrier-A", doc: int = 1, waiting: int = 0
       ) -> QueueEntry:  # fmt: skip
    return QueueEntry(UUID(int=n), UUID(int=doc), "heading", wording, f"ev {wording}", 2, carrier,
                      f"https://example.test/{doc}", waiting)  # fmt: skip


def test_group_key_ignores_case_spacing_dashes_and_punctuation() -> None:
    assert group_key("Heading – One:") == group_key("heading - one") == group_key(" HEADING ONE ")
    assert group_key("heading one") != group_key("heading two")


def test_groups_are_per_kind_wording_and_carrier() -> None:
    got = groups([qe(1, "Heading One"), qe(2, "heading one", doc=2), qe(3, "Heading One", "carrier-B"),
                  replace(qe(4, "Heading One"), kind="legend")])  # fmt: skip
    assert sorted((g.kind, g.carrier, len(g.entries)) for g in got) == [
        ("heading", "carrier-A", 2), ("heading", "carrier-B", 1), ("legend", "carrier-A", 1)]  # fmt: skip


def test_groups_sort_by_rows_waiting_counted_once_per_document_then_by_entries() -> None:
    got = groups([qe(1, "w1", doc=1, waiting=5), qe(2, "w1", doc=1, waiting=5),  # one doc: 5, not 10
                  qe(3, "w2", doc=2, waiting=7), qe(4, "w3", doc=3), qe(5, "w3", doc=4)])  # fmt: skip
    assert [(g.wording, g.waiting, len(g.entries)) for g in got] == [
        ("w2", 7, 1), ("w1", 5, 2), ("w3", 0, 2)]  # fmt: skip


def test_select_group_takes_one_carrier_unless_all_carriers() -> None:
    es = [qe(1, "Heading One"), qe(2, "heading one", "carrier-B"), qe(3, "other"),
          replace(qe(4, "Heading One"), kind="legend"), qe(5, "Heading One", None)]  # fmt: skip
    assert [e.entry_id.int for e in select_group(es, "heading", "HEADING ONE", "Carrier-A")] == [1]
    assert [e.entry_id.int for e in select_group(es, "heading", "heading one", "")] == [5]
    assert [e.entry_id.int for e in select_group(es, "heading", "heading one", None)] == [1, 2, 5]


def test_render_shows_the_wording_carrier_counts_each_entry_and_a_command() -> None:
    out = render(groups([qe(1, "Heading One", waiting=3), qe(2, "Heading One", doc=2)]))
    assert "heading" in out and "'Heading One'" in out and "carrier-A" in out
    assert "2 entries on 2 documents" in out and "rows waiting 3" in out
    assert "https://example.test/1 p2" in out and "ev Heading One" in out
    assert "confirm-group heading 'Heading One' LEVEL --carrier carrier-A --reviewer NAME" in out
