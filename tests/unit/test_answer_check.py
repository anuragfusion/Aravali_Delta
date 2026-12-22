"""The answer lab's guards (ops/answer_check.py). Ids are fictitious; nothing here is appetite content."""

from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from ops.answer_check import (
    Checked,
    Claim,
    ModelAnswer,
    Source,
    check_claim,
    closest_per_carrier,
    grade,
    match_classes,
    novel_first,
    numbers,
    split_at,
    stems,
)  # fmt: skip
from ops.answer_harness import add_case, load_cases, remove_case
from ops.answer_lab import Asked, Reference, Understood, validate
from ops.answer_lines import count_lines, list_claims, with_verdicts

SRC = {
    "S1": Source(
        "S1", "carrier-A", "p1", "state not confirmed", "Widgets:  $10,000\nminimum, up to $2M"
    )
}
NAMES = ("carrier-A", "carrier-B")


def _problem(text: str, quote: str, source: str = "S1") -> str | None:
    return check_claim(Claim(text=text, source=source, quote=quote), SRC, NAMES).problem


def test_a_true_quote_and_number_is_kept() -> None:
    assert _problem("The minimum is $10K", "$10,000 minimum") is None


def test_an_invented_quote_is_removed() -> None:
    assert _problem("The minimum is low", "minimum is very low") is not None


def test_an_invented_number_is_removed() -> None:
    assert _problem("The minimum is $15,000", "$10,000 minimum") is not None


def test_a_number_from_elsewhere_in_the_source_needs_its_own_quote() -> None:
    assert _problem("Up to $2M", "$10,000 minimum") is not None


def test_an_unknown_source_is_removed() -> None:
    assert _problem("The minimum is $10,000", "$10,000 minimum", "S9") is not None


def test_a_tiny_quote_proves_nothing() -> None:
    assert _problem("It is fine", "up") is not None


def test_one_carriers_text_is_never_told_as_anothers() -> None:
    assert _problem("carrier-B has a $10,000 minimum", "$10,000 minimum") is not None


@pytest.mark.parametrize(
    "said", ["Texas is not confirmed", "It is unconfirmed", "It cannot be confirmed"]
)
def test_the_model_never_speaks_about_state_confirmation(said: str) -> None:
    assert _problem(said, "$10,000 minimum") is not None


def test_the_model_cannot_add_a_field() -> None:
    with pytest.raises(ValidationError):
        ModelAnswer.model_validate({"claims": [], "state": "confirmed"})


def test_numbers_compare_at_full_size() -> None:
    assert numbers("$2.5 million, $25K, 1,000") == {2_500_000, 25_000, 1_000}


def test_class_names_match_by_root_closest_first() -> None:
    labels = ["Gadgeters", "Gadgeting - Metal", "Widget Makers"]
    assert match_classes(["gadgeter"], labels) == ["Gadgeters", "Gadgeting - Metal"]


def test_no_class_words_match_nothing() -> None:
    assert match_classes(["the", ""], ["Widget Makers"]) == []


@pytest.mark.parametrize(
    ("expected", "kept", "result"),
    [
        ("$10,000", ["minimum is $10K"], "pass"),
        ("$10,000; declined", ["minimum is $10K"], "missing"),
        ("$10,000", [], "not found"),
        ("Not found", [], "pass"),
        ("not found", ["minimum is $10K"], "should say not found"),
        ("declined", ["carrier-A declines it"], "pass"),
        ("", ["anything"], "missing"),
    ],
)
def test_grade(expected: str, kept: list[str], result: str) -> None:
    assert grade(expected, kept) == result


def test_saving_a_question_again_replaces_its_answer(tmp_path: Path) -> None:
    f = tmp_path / "cases.csv"
    add_case("Is it, ok?", "yes", f)
    add_case(" is it,  OK? ", "no; never", f)
    assert [(c.question, c.expected) for c in load_cases(f)] == [("is it, OK?", "no; never")]
    remove_case("is it, OK?", f)
    assert load_cases(f) == []


def test_split_at_marks_the_quote_as_the_source_prints_it() -> None:
    text = "Limits: “Up to\n $3M” frame"
    assert split_at(text, '"up to $3M"') == ("Limits: ", "“Up to\n $3M”", " frame")
    assert split_at(text, "not here") == (text, "", "")
    assert split_at(text, "") == (text, "", "")


PRINT = (
    "Certain coverages vary by state and may not be available to all of the businesses we serve."
)


def test_novel_first_moves_repeated_small_print_last_and_drops_nothing() -> None:
    assert novel_first([PRINT, PRINT + " Thanks.", "We write roofers in every county"]) == [0, 2, 1]


def test_novel_first_never_moves_a_chunk_that_adds_an_amount() -> None:
    assert novel_first([PRINT, PRINT + " Maximum $2M.", "We write roofers"]) == [0, 1, 2]


def test_novel_first_keeps_table_rows_that_differ_only_by_business() -> None:
    rows = [f"{c} | Business Auto: acceptable" for c in ("Floor covering stores", "Art galleries")]
    assert novel_first(rows) == [0, 1]


def test_count_lines_counts_a_class_once_and_keeps_unconfirmed_states_apart() -> None:
    got = count_lines(
        [
            ("carrier-A", "Auto (AUTO)", "class-1", "target", True),
            ("carrier-A", "Auto (AUTO)", "class-1", "declined", True),
            ("carrier-A", "Auto (AUTO)", "class-2", "unknown", False),
        ],
        ["US-TX"],
    )
    assert [(s.sid, s.state_note) for s in got] == [
        ("L1", "state confirmed: among US-TX"),
        ("L2", "state not confirmed"),
    ]
    assert "Auto (AUTO): 1 business classes (1 target, 1 declined)" in got[0].text
    assert "1 no clear level" in got[1].text
    claims = list_claims([SRC["S1"], *got])  # a text chunk is never listed
    assert len(claims) == 2
    by_id = {s.sid: s for s in got}
    assert all(check_claim(c, by_id, ["carrier-A", "carrier-B"]).problem is None for c in claims)


def test_a_verdict_is_stated_even_when_the_model_says_nothing() -> None:
    v = Source(
        "V1", "carrier-A", "verdict, page 1", "state not confirmed", "class-1: declined. Note: n"
    )
    assert [c.claim.text for c in with_verdicts([], [v, SRC["S1"]])] == [f"carrier-A: {v.text}"]


def test_the_models_retelling_of_a_verdict_is_set_aside_and_its_other_claims_stay() -> None:
    v = Source("V1", "carrier-A", "verdict, page 1", "state confirmed", "class-1: declined.")
    said = [
        Checked(Claim(text="will write class-1", source="V1", quote="class-1"), v, None),
        Checked(Claim(text="detail", source="S1", quote="detail"), SRC["S1"], None),
    ]
    assert [(c.by_code, c.problem) for c in with_verdicts(said, [v])] == [
        (True, None),
        (False, "already stated from SQL"),
        (False, None),
    ]


def test_a_claim_about_what_the_sources_do_not_say_is_removed() -> None:
    quote = SRC["S1"].text[:40]
    bad = Claim(text="The sources do not say whether it can be written.", source="S1", quote=quote)
    assert "no quote can prove" in (check_claim(bad, SRC, []).problem or "")


def test_a_class_that_says_it_is_without_the_thing_asked_is_not_a_match() -> None:
    labels = ["Hotels - No Restaurant", "Restaurants - Catering", "Vacant Buildings/Land"]
    assert match_classes(["restaurant"], labels) == ["Restaurants - Catering"]
    assert match_classes(["vacant building"], labels) == ["Vacant Buildings/Land"]


def test_a_footnote_mark_on_the_unit_does_not_change_the_number() -> None:
    assert numbers("up to $3 million1 for homes") == {3_000_000}


CARRIER_A = UUID("00000000-0000-0000-0000-00000000000a")
REF = Reference(
    {"carrier-A": CARRIER_A},
    {"BOP": "Businessowners"},
    frozenset({"US-TX"}),
    ((CARRIER_A, "Widgets"),),
)


def _read(**said: object) -> Asked:
    return validate(Understood.model_validate(said), REF)


def test_validate_keeps_known_intent() -> None:
    a = _read(carrier="carrier-A", class_phrases=["widgets"], intent="verdict", intent_sure=True)
    assert (a.intent, a.intent_unsure, a.wants_verdict) == ("verdict", False, True)


def test_validate_unsure_intent_marks_unsure() -> None:
    assert _read(intent="verdict").intent_unsure


def test_validate_list_intent_sets_wants_lines() -> None:
    a = _read(lines=["BOP"], states=["US-TX"], intent="list_carriers", intent_sure=True)
    assert (a.wants_lines, a.wants_verdict) == (True, True)


def test_validate_list_intent_with_class_uses_verdicts() -> None:
    a = _read(lines=["BOP"], class_phrases=["widgets"], intent="list_carriers", intent_sure=True)
    assert (a.wants_lines, a.wants_verdict, a.classes) == (False, True, ("Widgets",))


def test_validate_no_intent_wants_nothing() -> None:
    a = _read(lines=["BOP"], states=["US-TX"])
    assert (a.intent, a.wants_lines, a.wants_verdict) == (None, False, False)


@pytest.mark.parametrize("intent", ["rule_or_amount", "meaning", "outside"])
def test_a_rule_meaning_or_outside_question_asks_for_no_list_and_no_verdict(intent: str) -> None:
    a = _read(lines=["BOP"], states=["US-TX"], intent=intent, intent_sure=True)
    assert (a.wants_lines, a.wants_verdict) == (False, False)


def test_the_reader_cannot_invent_an_intent() -> None:
    with pytest.raises(ValidationError):
        Understood.model_validate({"intent": "answer"})


def test_a_list_question_has_no_class_cap() -> None:
    ids = [UUID(int=i) for i in range(1, 11)]
    ref = Reference({}, {}, frozenset(), tuple((c, f"Widgets kind {i}") for i, c in enumerate(ids)))
    said = {"class_phrases": ["widgets"], "intent_sure": True}
    listed = validate(Understood.model_validate({**said, "intent": "list_carriers"}), ref, 2)
    one = validate(Understood.model_validate({**said, "intent": "verdict"}), ref, 2)
    assert (len(listed.classes), len(one.classes)) == (10, 2)


def _crowded() -> tuple[UUID, UUID, UUID, list[tuple[UUID, str]]]:
    """One carrier prints many short widget classes; two print one long one each."""
    many, b, c = UUID(int=1), UUID(int=2), UUID(int=3)
    labels = [(many, f"Widgets {k}") for k in "ABCDEFGH"]
    labels += [(b, "Widgets for large outdoor storage sites"), (c, "Widgets made to order on site")]
    return many, b, c, labels


def test_closest_per_carrier_keeps_each_carriers_best_three() -> None:
    many, b, c, labels = _crowded()
    got = closest_per_carrier(["widgets"], labels, 3)
    owners = {o for o, x in labels if x in got}
    assert owners == {many, b, c}
    assert len([x for o, x in labels if o == many and x in got]) == 3


def test_a_client_question_keeps_every_carriers_closest_classes() -> None:
    many, b, c, labels = _crowded()
    ref = Reference({}, {}, frozenset(), tuple(labels))
    said = {"class_phrases": ["widgets"], "intent_sure": True}
    client = validate(Understood.model_validate({**said, "intent": "client"}), ref, 2)
    one = validate(Understood.model_validate({**said, "intent": "verdict"}), ref, 2)
    assert {o for o, x in labels if x in client.classes} == {many, b, c}
    assert len([x for o, x in labels if o == many and x in client.classes]) == 3  # not all 8
    assert {o for o, x in labels if x in one.classes} == {many}  # a top 2 overall: one carrier


def test_an_unknown_carrier_is_named_back() -> None:
    a = _read(carrier_as_written="Delta Mutual", intent="verdict", intent_sure=True)
    assert (a.carrier, a.unknown_carrier) == (None, "Delta Mutual")
    assert "Delta Mutual" in a.ignored


def test_a_misspelled_carrier_the_model_matched_is_not_flagged() -> None:
    a = _read(
        carrier="carrier-A", carrier_as_written="carier-A", intent="verdict", intent_sure=True
    )
    assert (a.carrier, a.unknown_carrier, a.ignored) == ("carrier-A", None, ())


def test_a_question_naming_any_carrier_is_specific() -> None:
    assert Understood(carrier_as_written="Delta Mutual").names_something
    assert Understood(states=["US-TX"]).names_something
    assert not Understood(lines=["BOP"]).names_something  # a line alone is not


def test_a_word_ending_in_y_meets_its_plural_in_ies() -> None:
    """ "pharmacy" missed a printed "Pharmacies" whenever the reader left out the plural (2026-12-22)."""
    assert stems("pharmacy") == stems("Pharmacies") == stems("pharmacies")
    assert match_classes(["pharmacy"], ["Pharmacies", "Pharmacists"]) == ["Pharmacies"]


def test_company_is_still_a_stop_word() -> None:
    """The y to i step comes after the stop words, or "company" would turn into a word to match."""
    assert stems("trucking company") == stems("trucking")


def test_business_is_a_stop_word_in_every_form() -> None:
    """ "landscaping business" matched no printed class at all (2026-12-22)."""
    assert stems("landscaping business") == stems("landscaping businesses") == stems("landscaping")
    assert match_classes(["landscaping business"], ["Landscapers", "Pet Groomers"]) == [
        "Landscapers"
    ]


def test_companies_is_a_stop_word_like_company() -> None:
    assert stems("trucking companies") == stems("trucking")


def test_store_is_a_word_to_match() -> None:
    """Dropped, "pet store" met 22 printed names (groomers, sitters) instead of 5 (2026-12-22)."""
    assert match_classes(["pet store"], ["Pet Stores", "Pet Groomers"]) == ["Pet Stores"]
