"""The reader's level table from THIS document's confirmed entries (ADR 0054). Synthetic wordings
("status-1", "heading-1") and levels are TEST values: they say nothing about any carrier's document."""

from datetime import UTC, datetime
from uuid import UUID

from core.enrichment.confirmed_levels import CONFIRMED_ENTRY, level_table
from core.enrichment.level_words import resolve_level
from core.models.legend import StoredLegendEntry

NOW = datetime(2026, 12, 13, tzinfo=UTC)


def entry(
    n: int, kind: str, wording: str, level: str | None, code: str | None = None
) -> StoredLegendEntry:
    who = "anurag" if (level or code) else None
    return StoredLegendEntry(UUID(int=n), UUID(int=99), 1, kind, None, False, wording, wording,
                             level, who, NOW if who else None, code)  # fmt: skip


def test_a_confirmed_legend_or_heading_entry_gives_its_level_keyed_by_wording_with_no_carrier() -> (
    None
):
    t = level_table([entry(1, "legend", "Status-1 *", "target"),
                     entry(2, "heading", "Heading  One", "declined")], 0.9)  # fmt: skip
    assert set(t) == {(None, "status-1"), (None, "heading one")}
    assert t[(None, "status-1")].evidence == f"{CONFIRMED_ENTRY}:{UUID(int=1)}"
    choice = resolve_level(None, "carrier-A", "STATUS-1", t)  # any carrier: no carrier key
    assert (choice.level, choice.evidence) == ("target", f"{CONFIRMED_ENTRY}:{UUID(int=1)}")


def test_unconfirmed_and_lob_entries_give_nothing() -> None:
    t = level_table(
        [entry(1, "legend", "status-1", None), entry(2, "lob", "line-1", None, "GL")], 0.9
    )
    assert t == {}
    assert resolve_level(None, None, "status-1", t).level == "unknown"


def test_one_wording_confirmed_with_two_levels_on_a_document_gives_no_level() -> None:
    """A contradiction is the person's to fix, never a pick (as `load_level_words` refuses one)."""
    t = level_table([entry(1, "legend", "status-1", "target"),
                     entry(2, "heading", "Status-1", "declined"),
                     entry(3, "heading", "heading-1", "restricted")], 0.9)  # fmt: skip
    assert set(t) == {(None, "heading-1")}


def test_the_same_level_twice_keeps_the_first_entry_as_evidence() -> None:
    t = level_table([entry(1, "legend", "status-1", "target"),
                     entry(2, "heading", "status-1", "target")], 0.8)  # fmt: skip
    assert t[(None, "status-1")].evidence.endswith(str(UUID(int=1)))
    assert t[(None, "status-1")].confidence == 0.8
