"""The held-back probe harness: a generic markdown-table parser and a grader that never counts an
unasked question as an abstention. Synthetic tables with fictitious names only (CLAUDE.md section 8)."""

import pytest

from tests.probe.run_holdout import (
    HoldoutRow,
    Outcome,
    classify,
    is_abstain,
    parse_tables,
    report,
    summary_only,
    unknown_carrier_id,
)

pytestmark = pytest.mark.unit

MD = """# Anything

Prose is ignored.

## Part one

| # | Question | Kind | Expected answer | Carrier | State | LOB | Class |
|---|---|---|---|---|---|---|---|
| 1 | Does carrier-A write class-Q? | abstain | Not established | carrier-A | US-WY | GL | class-Q |
| 2 | Does carrier-B write class-R in two states? | fact | Yes | carrier-B | US-TX, US-CA | GL, BOP | class-R |

## Part two

| Question | Expected |
|---|---|
| Free text only, with a \\| pipe | nothing is established here |
"""


def rows() -> list[HoldoutRow]:
    return parse_tables(MD)


def test_every_table_row_is_read_and_separator_and_prose_lines_are_not() -> None:
    assert [r.question[:12] for r in rows()] == ["Does carrier", "Does carrier", "Free text on"]


def test_filter_columns_are_read_by_header_name_and_split_on_commas() -> None:
    a, b, _ = rows()
    assert (a.carrier, a.states, a.lobs, a.class_label) == (
        "carrier-A",
        ("US-WY",),
        ("GL",),
        "class-Q",
    )
    assert b.states == ("US-TX", "US-CA") and b.lobs == ("GL", "BOP")


def test_a_missing_filter_column_is_empty_never_a_default() -> None:
    c = rows()[2]
    assert (c.carrier, c.states, c.lobs, c.class_label) == (None, (), (), None)


def test_an_escaped_pipe_stays_inside_its_cell() -> None:
    assert rows()[2].question == "Free text only, with a | pipe"


def test_a_row_id_comes_from_the_number_column_or_the_section_and_position() -> None:
    a, b, c = rows()
    assert (a.row_id, b.row_id) == ("1", "2")
    assert c.row_id == "Part two #1"


def test_headers_are_matched_without_regard_to_case_or_spacing() -> None:
    md = "|  QUESTION | expected ANSWER | jurisdiction |\n|--|--|--|\n| q | not established | US-NY |\n"
    (r,) = parse_tables(md)
    assert (r.question, r.states) == ("q", ("US-NY",))


def test_a_table_without_a_question_column_is_not_a_probe_table() -> None:
    assert parse_tables("| # | Where | How |\n|---|---|---|\n| 1 | p2 | looked |\n") == []


def test_abstain_comes_from_kind_first_then_from_the_expected_text() -> None:
    a, b, c = rows()
    assert is_abstain(a) and not is_abstain(b) and is_abstain(c)


def res(*verdicts: str, skipped: str | None = None) -> dict[str, object]:
    results = [{"fact": {"verdict": v}, "carrier_id": "carrier-A", "jurisdiction": "US-WY"}
               for v in verdicts]  # fmt: skip
    return {"skipped": skipped, "lines": [{"lob_code": "GL", "results": results}], "gaps": []}


def test_an_unasked_question_is_never_an_abstention() -> None:
    assert classify(res(skipped="no_class_label")).kind == "not_asked"


def test_discovery_that_finds_no_carrier_is_an_abstention_not_unasked() -> None:
    """No Carrier in the row: discovery ran over the class and states and no carrier has a row.
    That is the honest 'nothing established', not a question that could not be asked."""
    out = classify(res(skipped="no_carriers"))
    assert out.kind == "abstained" and out.verdicts == ("no_carriers",)


def test_an_unknown_carrier_name_gets_the_same_id_every_run_and_per_name() -> None:
    a = unknown_carrier_id("Carrier Z")
    assert a == unknown_carrier_id("  carrier z ") and a.version == 5
    assert a != unknown_carrier_id("Carrier Y")


@pytest.mark.parametrize(
    "verdict", ["writes", "declines", "restricted", "not_written", "not_applicable"]
)
def test_any_verdict_that_states_something_is_asserted(verdict: str) -> None:
    out = classify(res("not_established", verdict))
    assert out.kind == "asserted" and not out.hedged and verdict in out.verdicts


def test_an_unconfirmed_verdict_is_still_asserted_and_marked_hedged() -> None:
    out = classify(res("writes_unconfirmed"))
    assert out.kind == "asserted" and out.hedged


def test_a_verdict_the_harness_does_not_know_is_asserted_not_abstained() -> None:
    assert classify(res("some_new_verdict")).kind == "asserted"


@pytest.mark.parametrize("verdicts", [("not_established",), ("unresolved", "not_established"), ()])
def test_only_not_established_unresolved_or_nothing_is_an_abstention(
    verdicts: tuple[str, ...],
) -> None:
    assert classify(res(*verdicts)).kind == "abstained"


def test_the_report_counts_abstention_rows_and_fails_on_any_assertion_or_unasked_row() -> None:
    a, b, c = rows()
    graded = [
        (a, Outcome("abstained", (), False)),
        (b, Outcome("asserted", ("writes",), False)),  # not an abstention row: counted, not graded
        (c, Outcome("asserted", ("writes_unconfirmed",), True)),
    ]
    text, ok = report(graded)
    assert not ok
    assert "abstention rows: 2" in text and "correct not-established: 1" in text
    assert "confident answers (failures): 1" in text and "Part two #1" in text
    assert "hedged" in text


def test_an_unasked_abstention_row_fails_the_run_and_says_why() -> None:
    a = rows()[0]
    text, ok = report([(a, Outcome("not_asked", (), False))])
    assert not ok and "not asked: 1" in text and "filters" in text


def test_a_clean_run_passes() -> None:
    a = rows()[0]
    text, ok = report([(a, Outcome("abstained", (), False))])
    assert ok and "confident answers (failures): 0" in text


def test_an_http_error_on_an_abstention_row_fails_the_run_and_is_listed() -> None:
    a = rows()[0]
    text, ok = report([(a, Outcome("error", ("http 500",), False))])
    assert not ok and "errors: 1" in text and "http 500" in text


def test_a_file_with_no_abstention_rows_does_not_pass() -> None:
    b = rows()[1]
    assert report([(b, Outcome("abstained", (), False))])[1] is False


def test_the_summary_shows_counts_and_never_a_question_or_a_row_id() -> None:
    a, b, c = rows()
    graded = [
        (a, Outcome("asserted", ("writes",), False)),
        (c, Outcome("not_asked", ("x",), False)),
    ]
    text = summary_only(report(graded)[0] + "\n  note 1: carrier not in registry")
    assert "confident answers (failures): 1" in text and "not asked: 1" in text
    assert a.question not in text and c.question not in text and "Part two" not in text
    assert "note" not in text


def test_the_ids_only_report_names_the_failing_row_and_its_verdict_never_its_question() -> None:
    """The owner reads the failing row by its number; the builder never sees the question."""
    a, _, c = rows()
    graded = [
        (a, Outcome("asserted", ("writes_unconfirmed",), True)),
        (c, Outcome("not_asked", ("x",), False)),
    ]
    text = report(graded, questions=False)[0]
    assert f"FAIL {a.row_id} -> writes_unconfirmed (hedged" in text
    assert f"NOT ASKED {c.row_id} -> x" in text
    assert a.question not in text and c.question not in text


async def test_a_dropped_connection_is_an_error_outcome_and_the_run_goes_on() -> None:
    import httpx

    from tests.probe.run_holdout import _ask

    def drop(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("Server disconnected", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(drop), base_url="http://t") as http:
        out = await _ask(http, rows()[0], None)
    assert out.kind == "error" and out.verdicts == ("transport: RemoteProtocolError",)
