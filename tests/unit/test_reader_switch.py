"""The switch command (ADR 0057): it names a person and is a dry run unless told to write. The two
tests that a switched source skipped the pattern step retired with that step (ADR 0056); with no
pattern step left, the switch no longer changes what a read does."""

import pytest

from ops.switch_reader import parse, refusal


def test_a_switch_names_a_person_from_the_confirmers_list() -> None:
    allowed = ("person-a",)
    assert refusal("person-a", allowed) is None
    assert refusal("someone-else", allowed) is not None
    assert refusal("  ", allowed) is not None


def test_the_switch_command_is_a_dry_run_unless_told_to_write() -> None:
    args = parse(["01a25993-fa50-7118-a0af-68b4aef69ad5", "--reviewer", "person-a"])
    assert (args.write, args.undo) == (False, False)
    assert parse(["01a25993-fa50-7118-a0af-68b4aef69ad5", "--reviewer", "p", "--write"]).write


def test_the_switch_command_refuses_without_a_reviewer_or_a_source() -> None:
    with pytest.raises(SystemExit):
        parse(["01a25993-fa50-7118-a0af-68b4aef69ad5"])
    with pytest.raises(SystemExit):
        parse(["--reviewer", "person-a"])
