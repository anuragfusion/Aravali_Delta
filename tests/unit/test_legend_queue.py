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


def test_merged_groups_join_one_wording_over_carriers_and_confirm_with_all_carriers() -> None:
    es = [qe(1, "Heading One"), qe(2, "heading one", "carrier-B", doc=2), qe(3, "other")]
    got = groups(es, merge_carriers=True)
    assert sorted((g.wording, len(g.entries), g.carriers) for g in got) == [
        ("Heading One", 2, ("carrier-A", "carrier-B")), ("other", 1, ("carrier-A",))]  # fmt: skip
    out = render(got)
    assert "--all-carriers" in out and "--carrier " not in out and "carrier-B" in out


def test_merged_view_is_off_by_default_so_a_carrier_is_never_merged_unasked() -> None:
    es = [qe(1, "w"), qe(2, "w", "carrier-B", doc=2)]
    assert len(groups(es)) == 2 and not any(g.merged for g in groups(es))


LOBS = {"GL": "General liability", "UMB": "Umbrella / excess", "AUTO": "Commercial auto"}


def test_a_lob_is_suggested_only_when_its_code_or_name_is_the_printed_wording() -> None:
    from ops.legend_queue import suggest_codes

    assert suggest_codes("gl", LOBS) == "GL"
    assert suggest_codes("General  Liability", LOBS) == "GL"
    assert suggest_codes("Umbrella", LOBS) is None  # close is not equal: a person decides
    assert suggest_codes("Prop", LOBS) is None  # no code exists for it
    assert suggest_codes("GL, BOP", LOBS) is None  # several lines are never guessed


def test_a_suggestion_is_only_text_on_a_lob_command_never_a_confirmation() -> None:
    lob = replace(qe(1, "GL"), kind="lob")
    assert "confirm-group lob GL GL  (suggested" in render(groups([lob]), LOBS)
    assert "suggested" not in render(groups([replace(lob, kind="legend")]), LOBS)
