"""A source a person switched to the page reader gets no pattern drafts, so the reader's gate opens
(ADR 0057). Pure: the pattern step is replaced by a sentinel, so no chunk content is needed."""

from dataclasses import dataclass
from typing import Any

import pytest

from core.enrichment import appetite_rows
from core.enrichment.appetite_rows import pattern_drafts
from ops.switch_reader import parse, refusal


@dataclass(frozen=True)
class _Chunk:
    name: str


def _sentinel(calls: list[Any]) -> Any:
    def fake(chunks: list[Any], carrier: str | None) -> tuple[list[Any], tuple[str, ...]]:
        calls.append((chunks, carrier))
        return [_Chunk("drafted")], ()

    return fake


def test_a_switched_source_never_reaches_the_pattern_step(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(appetite_rows, "attach_appetite", _sentinel(calls))
    chunks = [_Chunk("a"), _Chunk("b")]
    out = pattern_drafts(chunks, "carrier-a", switched=True)  # type: ignore[arg-type]
    assert out == chunks and out is not chunks and calls == []


def test_a_source_not_switched_gets_exactly_the_pattern_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(appetite_rows, "attach_appetite", _sentinel(calls))
    chunks = [_Chunk("a")]
    out = pattern_drafts(chunks, "carrier-a", switched=False)  # type: ignore[arg-type]
    assert out == [_Chunk("drafted")] and calls == [(chunks, "carrier-a")]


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
