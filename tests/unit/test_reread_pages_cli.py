"""ops.reread_pages (migration 0045): a cached reply is discarded only by a named person with a reason.
Without either the tool exits non-zero before it opens a connection."""

from typing import Any
from uuid import uuid4

import pytest

import ops.reread_pages as cli
from core.chunking.tables_schema import TablesReading
from core.config.settings import Settings
from core.enrichment.read_document import tables_version_for, versions_for
from core.reader_run import read_config_for
from tests.unit.test_reader_ingest import doc

pytestmark = pytest.mark.unit
SOURCE = ["--source", str(uuid4()), "--page", "3"]


@pytest.fixture
def no_db(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("the database was reached")

    monkeypatch.setattr(cli, "create_engine", refuse)
    monkeypatch.setattr(cli, "get_settings", refuse)


@pytest.mark.parametrize(
    "argv",
    [
        [*SOURCE, "--reason", "looks like a miss"],  # no --by
        [*SOURCE, "--by", "person-a"],  # no --reason
        [*SOURCE, "--by", "  ", "--reason", "looks like a miss"],  # a blank --by
        [*SOURCE, "--by", "person-a", "--reason", " "],  # a blank --reason
        ["--page", "3", "--by", "person-a", "--reason", "r"],  # no --source
        [*SOURCE[:2], "--by", "person-a", "--reason", "r"],  # no --page
    ],
)
def test_reread_without_a_named_person_and_a_reason_exits_nonzero_with_no_db_call(
    argv: list[str], no_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["ops.reread_pages", *argv])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code not in (0, None)


def test_the_pages_are_read_once_each_in_order() -> None:
    a = cli.parse([*SOURCE, "--page", "1", "--page", "3", "--by", "p", "--reason", "r"])
    assert a.page == [1, 3] and not a.dry_run


def test_the_side_by_side_counts_sections_classes_and_legend_entries() -> None:
    sec = {"reading": {"sections": [{"classes": [{}, {}]}, {"classes": [{}]}]}, "failure": None}
    leg = {"reading": {"legend": [{}]}, "failure": None}
    old = {(2, "sections"): {"reading": {"sections": []}, "failure": None}}
    lines = cli.side_by_side([2], old, {(2, "sections"): sec, (2, "legend"): leg})
    assert "old: 0 sections, 0 classes" in lines[0] and "new: 2 sections, 3 classes" in lines[0]
    assert "old: none stored" in lines[1] and "new: 1 legend entries" in lines[1]
    assert "read failed; old reply kept" in cli.side_by_side([2], old, {})[0]


def test_the_reread_reads_with_the_ingest_config_so_a_half_is_tried_as_often() -> None:
    from dataclasses import replace

    from core.config.settings import Settings
    from core.reader_run import read_config_for

    s = Settings()
    ref = read_config_for(s, "GLOBAL", "t", "carrier-A")
    got = cli.config(s, "carrier-A")
    assert got.attempts == s.reader_read_attempts
    assert replace(got, scope=ref.scope) == ref


def test_a_failed_half_names_its_failure() -> None:
    lines = cli.side_by_side([2], {}, {}, {(2, "sections"): "gateway"})
    assert "read failed (gateway); old reply kept" in lines[0]
    assert "new: read failed; old reply kept" in lines[1]


# ---- --kind (ADR 0058, T4) ---------------------------------------------------------------------------

BASE = [*SOURCE, "--by", "p", "--reason", "r"]


def test_the_default_kinds_are_the_two_current_halves() -> None:
    assert cli.parse(BASE).kind == ("sections", "legend")


def test_the_tables_half_may_be_read_alone_or_with_the_others() -> None:
    assert cli.parse([*BASE, "--kind", "tables"]).kind == ("tables",)
    assert cli.parse([*BASE, "--kind", "tables,legend,sections"]).kind == (
        "sections", "legend", "tables",
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["sections", "legend,tables", "rows", ""])
def test_an_unknown_kind_or_sections_without_legend_is_refused(kind: str) -> None:
    with pytest.raises(SystemExit) as e:
        cli.parse([*BASE, "--kind", kind])
    assert e.value.code not in (0, None)


def test_the_side_by_side_counts_tables_and_rows_only_for_the_kinds_named() -> None:
    tab = {"reading": {"tables": [{"rows": [{}, {}]}, {"rows": []}]}, "failure": None}
    lines = cli.side_by_side([2], {}, {(2, "tables"): tab}, kinds=("tables",))
    assert lines == [f"p2 {'tables':<8} old: {'none stored':<28} new: 2 tables, 2 rows"]


def test_a_tables_read_is_keyed_as_ingest_keys_it_once_that_half_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(
        "READER_TABLES_ENABLED", raising=False
    )  # a shell running a tables read sets it
    s = Settings()
    on = read_config_for(s.model_copy(update={"reader_tables_enabled": True}), "GLOBAL", "t", None)
    got = cli.config(s, None, tables=True)
    assert versions_for(got) == versions_for(on) and tables_version_for(got) == tables_version_for(
        on
    )
    assert cli.config(s, None).tables is False


async def test_reading_only_the_tables_half_makes_no_sections_or_legend_call() -> None:

    seen: list[Any] = []

    class Gw:
        async def llm_extract_page(self, system: str, data: str, schema: Any, *a: Any) -> Any:
            seen.append(schema)
            return schema.model_validate({"tables": []})

    new, failed = await cli.read_kinds(
        Gw(), doc(2), {}, cli.config(Settings(), None, True), ("tables",)
    )
    assert seen == [TablesReading, TablesReading] and failed == {}
    assert set(new) == {(1, "tables"), (2, "tables")}
