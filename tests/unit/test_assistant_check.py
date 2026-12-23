"""The test assistant's guards (ops/assistant_check.py). Names are fictitious; nothing here is appetite content."""

from dataclasses import replace

import pytest

from ops.answer_check import Source
from ops.answer_lines import count_lines, list_claims
from ops.assistant_check import (
    ONE_RISK,
    check_carrier_line,
    check_general_line,
    cites,
    group_verdicts,
    limit_rows,
    no_list_line,
    route_for,
    short_names,
    verdict_cap,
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
    ("intent", "unsure", "specific", "route"),
    [
        ("meaning", False, False, "general"),
        ("meaning", False, True, "both"),
        ("outside", False, True, "both"),
        ("verdict", False, False, "carrier"),
        (None, False, False, "both"),
    ],
)
def test_the_guides_are_never_skipped_for_a_market_question(
    intent: str | None, unsure: bool, specific: bool, route: str
) -> None:
    """Was choose_route (the model's own route); since A2 the route comes from the intent."""
    assert route_for(intent, unsure, specific) == route


def test_route_for_unsure_is_both() -> None:
    assert route_for("meaning", True, False) == "both"
    assert route_for("verdict", True, False) == "both"


def test_route_for_no_intent_is_both() -> None:
    assert route_for(None, False, False) == "both"


def test_route_for_general_with_carrier_is_both() -> None:
    assert route_for("meaning", False, True) == "both"


def test_route_for_outside_with_state_is_both() -> None:
    assert route_for("outside", False, True) == "both"
    assert route_for("outside", False, False) == "outside"


def test_route_for_list_is_carrier() -> None:
    assert route_for("list_carriers", False, False) == "carrier"


def test_route_for_client_and_one_risk_read_both() -> None:
    assert route_for("client", False, True) == "both"
    assert route_for("needs_underwriter", False, False) == "both"


def test_the_one_risk_reply_says_nobody_may_or_may_not_bind() -> None:
    said = ONE_RISK.lower()
    assert not any(w in said for w in ("only", "underwriter", "bind", "appointed"))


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
        ("V1", "Widgets: big: BOP target, WC declined, GL listed (level not readable)"),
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


def _verdict(sid: str, carrier: str, level: str) -> Source:
    text = f"Some line (GL), business class Widgets: {level}."
    return Source(sid, carrier, "verdict, page 1", "state confirmed: US-TX", text)


def test_group_verdicts_keeps_unknown_level_as_not_readable() -> None:
    out = group_verdicts([_verdict("V1", "Beta North America", "unknown")])
    assert [(s.carrier, s.text) for s in out] == [
        ("Beta North America", "Widgets: GL listed (level not readable)")
    ]


def test_group_verdicts_unknown_never_reads_as_declined() -> None:
    told = {"V1": group_verdicts([_verdict("V1", "Beta North America", "unknown")])[0]}
    assert check_carrier_line("Beta declines widgets [V1].", told, NAMES, "")[0] == ""
    assert check_carrier_line("Beta lists widgets [V1].", told, NAMES, "")[0]


def test_grouped_verdicts_keep_their_placement_and_guide_date() -> None:
    def v(sid: str, held: str, dated: str = "") -> Source:
        s = _verdict(sid, "Beta North America", "target")
        return Source(s.sid, s.carrier, s.where, s.state_note, s.text, dated=dated, placement=held)

    out = group_verdicts(
        [
            v("V1", "licence held", "2025"),
            v("V2", "licence held", "2025"),
            v("V3", "licence not held"),
        ]
    )
    assert [(s.placement, s.dated) for s in out] == [
        ("licence held", "2025"),
        ("licence not held", ""),
    ]


def test_grouped_verdicts_keep_their_page_link() -> None:
    """Two guides of one carrier can share a page number: the link keeps them apart, and survives."""
    a, b = "https://carrier.example/a.pdf#page=4", "https://carrier.example/b.pdf#page=4"
    s = _verdict("V1", "Beta North America", "target")
    out = group_verdicts(
        [replace(s, link=a), replace(s, sid="V2", link=a), replace(s, sid="V3", link=b)]
    )
    assert [x.link for x in out] == [a, b]


def test_list_rows_keep_every_carrier() -> None:
    carriers = [f"carrier-{i:02}" for i in range(1, 81)]
    counted = count_lines(
        [(c, "Widgets (GL)", "widgets", "target", True) for c in carriers], ["US-TX"]
    )
    assert [s.carrier for s in counted] == carriers
    assert len(list_claims(counted)) == 80
    told = group_verdicts([_verdict(f"V{i}", c, "target") for i, c in enumerate(carriers, 1)])
    assert [s.carrier for s in told] == carriers


def test_a_client_question_has_no_verdict_cap() -> None:
    assert verdict_cap("client", 60) is None


def test_a_list_question_has_no_verdict_cap() -> None:
    assert verdict_cap("list_carriers", 60) is None
    assert verdict_cap("verdict", 60) == 60
    assert verdict_cap(None, 60) == 60


def test_no_guide_line_says_library_not_market() -> None:
    said = no_list_line(("BOP",), ("US-TX",))
    assert "BOP" in said and "US-TX" in said and "library, not the market" in said
    # page text of a guide may still name it (2026-12-22, aviation)
    assert "no guide" not in said.lower()
    assert not any(w in said.lower() for w in ("no carrier", "nobody", "no one", "not written"))
