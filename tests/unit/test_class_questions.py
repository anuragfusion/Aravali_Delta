"""The class-question test's pure parts (ops/class_questions.py). Names are obviously fictitious."""

import pytest

from ops.class_questions import (
    ROTATION,
    Seed,
    agreed,
    carrier_words,
    drop_overlap,
    is_hit,
    keep_distinct,
    label_in_question,
    line_for,
    refusal,
    state_for,
)

pytestmark = pytest.mark.unit


def seed(state: str = "US-TX") -> Seed:
    return Seed(
        "f1",
        "development",
        "Carrier-X",
        "x.pdf",
        1,
        "Class-1",
        None,
        None,
        "Preferred",
        state,
        "plain",
    )


def q(label: str, answers: list[str]) -> dict:
    return {"seed": {"class_label": label}, "answers": [{"label": a} for a in answers]}


def test_a_printed_line_maps_through_the_owners_column_table_only() -> None:
    assert line_for("BOP (Available in 29 states)") == "BOP"
    assert line_for("Workers' Comp") == "WC"
    assert line_for("Lead Umbrella") is None and line_for(None) is None


def test_a_national_fact_gets_a_rotation_state_and_a_stated_one_keeps_its_own() -> None:
    assert state_for("f1", [], national=True) in {f"US-{s}" for s in ROTATION}
    assert state_for("f1", ["US-OH"], national=False) == "US-OH"
    assert state_for("f1", ["CA-ON"], national=False) is None  # the test asks US states only
    assert state_for("f1", ["US-OH", "US-PA"], national=False) == state_for(
        "f1", ["US-PA", "US-OH"], False
    )


def test_a_question_must_name_its_state_and_never_a_carrier() -> None:
    words = carrier_words(["The Carrier-X Insurance", "Texas Carrier-Y"])
    assert "texas" not in words  # a state's name is never read as a carrier
    assert refusal("who writes bop for florists in Texas?", seed(), words) is None
    assert refusal("who writes bop for florists in Ohio?", seed(), words) == "state not named"
    assert refusal("does Carrier-X Insurance write florists in Texas", seed(), words).startswith(
        "names"
    )


def test_a_printed_name_of_two_words_copied_whole_is_flagged() -> None:
    assert label_in_question("who writes Auto  Body Shop in Texas", "Auto Body Shop")
    assert not label_in_question("who writes florists in Texas", "Florists")


def test_only_the_names_every_judge_picked_count_and_bad_numbers_are_dropped() -> None:
    assert agreed(["A", "B", "C"], [[1, 2, 9], [2, 3, 1]]) == ["A", "B"]
    assert agreed(["A"], [[1], []]) == []


def test_a_split_keeps_one_question_per_business() -> None:
    kept = keep_distinct([q("Class-1", ["Class-1", "Class-1b"]), q("Class-1b", ["Class-1b"]),
                          q("Class-2", ["Class-2"])])  # fmt: skip
    assert [k["seed"]["class_label"] for k in kept] == ["Class-1", "Class-2"]


def test_a_held_back_question_sharing_an_answer_with_development_is_dropped() -> None:
    held = [q("Class-1", ["Class-1"]), q("Class-3", ["Class-3"])]
    assert [h["seed"]["class_label"] for h in drop_overlap(held, [q("Class-0", ["Class-1"])])] == [
        "Class-3"
    ]


def test_a_hit_is_the_right_carriers_chunk_holding_an_answer_name_not_excluded() -> None:
    answers = {"Class-1": {"Carrier-X"}}
    assert is_hit(answers, "Carrier-X", "Guide - Class-1 - BOP: Preferred.", "unstated")
    assert not is_hit(answers, "Carrier-Y", "Guide - Class-1 - BOP: Preferred.", "stated")
    assert not is_hit(answers, "Carrier-X", "Guide - Class-1 - BOP: Preferred.", "excluded")
    assert not is_hit(answers, "Carrier-X", "Guide - Class-2 - BOP: Preferred.", "stated")
