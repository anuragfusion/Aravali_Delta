"""ops.reread_pages (migration 0045): a cached reply is discarded only by a named person with a reason.
Without either the tool exits non-zero before it opens a connection."""

from uuid import uuid4

import pytest

import ops.reread_pages as cli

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
