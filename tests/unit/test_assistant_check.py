"""The test assistant's guards (ops/assistant_check.py). Names are fictitious; nothing here is appetite content."""

import pytest

from ops.answer_check import Source
from ops.assistant_check import (
    check_carrier_line,
    check_general_line,
    choose_route,
    cites,
    group_verdicts,
    limit_rows,
    short_names,
)  # fmt: skip

NAMES = short_names(["The Alpha Insurance Group", "Beta North America"])
SRC = {
    "S1": Source("S1", "The Alpha Insurance Group", "page 1", "state not confirmed", "Widgets up to $3M, 2 years."),
    "S2": Source("S2", "Beta North America", "page 2", "state confirmed", "Widgets up to $7M"),
    "V1": Source("V1", "The Alpha Insurance Group", "page 3", "state confirmed", "Widgets: BOP declined"),
}  # fmt: skip


def line(text: str, question: str = "") -> str:
    return check_carrier_line(text, SRC, NAMES, question)[0]


@pytest.mark.parametrize(
    ("wanted", "carrier", "market", "has_class", "route"),
    [
        ("general", False, False, False, "general"),
        ("general", True, False, False, "both"),
        ("general", False, True, False, "both"),
        ("general", False, False, True, "both"),
        ("carrier", False, False, False, "carrier"),
        ("nonsense", False, False, False, "both"),
    ],
)
def test_the_guides_are_never_skipped_for_a_market_question(
    wanted: str, carrier: bool, market: bool, has_class: bool, route: str
) -> None:
    assert choose_route(wanted, carrier, market, has_class) == route


def test_a_cited_fact_is_kept() -> None:
    assert line("- **Alpha**: up to $3M for widgets [S1].") == "- **Alpha**: up to $3M for widgets [S1]."  # fmt: skip


def test_several_ids_in_one_bracket_are_read() -> None:
    assert cites("a [S1, V2] b [S3]") == ["S1", "V2", "S3"]


def test_a_number_in_no_cited_source_is_removed() -> None:
    assert line("Alpha takes up to $7M [S1].") == ""


def test_a_number_written_as_a_word_is_checked() -> None:
    assert line("Alpha wants five years [S1].") == ""
    assert line("Alpha wants two years [S1].")


def test_one_of_them_is_not_a_number() -> None:
    assert line("Alpha takes widgets, and this is one of them [S1].")


def test_a_number_from_the_question_is_allowed() -> None:
    assert line("The $9M client is over the limit of Alpha [S1].", "a $9M client")


def test_a_carrier_needs_a_source_from_that_carrier() -> None:
    assert line("Beta takes widgets [S1].") == ""
    assert line("Beta takes widgets.") == ""


def test_asking_a_carrier_needs_no_source() -> None:
    assert line("- Ask Beta whether widgets fit.")
    assert line("- Beta does not state a limit.")


def test_saying_a_carrier_does_not_cover_something_needs_a_source() -> None:
    assert line("- Beta does not cover widgets.") == ""


def test_an_unknown_source_id_is_removed() -> None:
    assert line("Alpha takes widgets [S9].") == ""


def test_a_bullet_goes_when_its_first_sentence_goes() -> None:
    text, why = check_carrier_line("- Beta takes $1M [S2]. It is a good fit.", SRC, NAMES, "")
    assert text == "" and len(why) == 2


def test_a_later_bad_sentence_goes_alone() -> None:
    assert line("- Alpha takes widgets [S1]. It takes $8M [S1].") == "- Alpha takes widgets [S1]."


def test_a_verdict_may_not_be_turned_round() -> None:
    assert line("Alpha lists widgets as acceptable [V1].") == ""
    assert line("Alpha lists widgets as declined [V1].")


def test_the_model_may_not_confirm_a_state() -> None:
    assert line("Alpha is confirmed for Texas [S1].") == ""
    assert line("Alpha is unconfirmed for widgets [S1].") == ""


@pytest.mark.parametrize(
    "text", ["Alpha is good at this", "Usually $500", "Often 10%", "Required in Texas"]
)
def test_general_knowledge_names_no_carrier_amount_or_state(text: str) -> None:
    assert check_general_line(text, NAMES, ["Texas"])


def test_general_knowledge_may_repeat_the_users_own_amount() -> None:
    assert check_general_line("Is $2M the rebuild cost?", NAMES, (), "building is $2M") is None
    assert check_general_line("Is $4M the rebuild cost?", NAMES, (), "building is $2M")


def test_verdicts_are_grouped_by_carrier_page_and_state_and_none_is_changed() -> None:
    def v(sid: str, lob: str, level: str, note: str = "state confirmed: US-TX") -> Source:
        text = f"Some line ({lob}), business class Widgets: big: {level}."
        return Source(sid, "Beta North America", "verdict, page 1", note, text)

    out = group_verdicts([v("V1", "BOP", "target"), v("V2", "WC", "declined"), v("V3", "GL", "unknown"),
                          v("V4", "BOP", "declined", "state not confirmed: US-OH")])  # fmt: skip
    assert [(s.sid, s.text) for s in out] == [
        ("V1", "Widgets: big: BOP target, WC declined"),
        ("V2", "Widgets: big: BOP declined"),
    ]


def test_a_verdicts_note_is_kept() -> None:
    s = Source("V1", "Beta", "p", "n", "Some line (BOP), business class Widgets: restricted. Note: small only")  # fmt: skip
    assert "small only" in group_verdicts([s])[0].text


def test_rows_sql_holds_are_limited_and_prose_never_is() -> None:
    assert limit_rows([True, False, True, True, False], 2) == [0, 1, 2, 4]


def test_a_page_number_inside_the_brackets_is_dropped() -> None:
    assert line("Alpha declined widgets [V1, page 3].") == "Alpha declined widgets [V1]."
    assert line("Alpha takes 9 widgets [S1, page 9].") == ""


def test_an_example_may_have_figures_only_when_a_term_is_explained_and_never_a_price() -> None:
    example = "A building worth $1M with an 80% clause needs $800,000."
    assert check_general_line(example, NAMES, teaching=True) is None
    assert check_general_line(example, NAMES)
    assert check_general_line("The premium is often $500.", NAMES, teaching=True)
    assert check_general_line("Shops pay $500 a year.", NAMES, teaching=True)
    defined = "Insure to a set share, often 80%, or pay a lower premium than you should."
    assert check_general_line(defined, NAMES, teaching=True) is None
