"""The bake-off report (owner ruling 2026-12-09): each count on its own line with its own run-to-run
spread, no single "accuracy", agreement labelled as agreement with the current reader. A count with
no spread beside it says nothing, so the report never prints one without it."""

import pytest

from ops.bakeoff_report import format_report

pytestmark = pytest.mark.unit


def call(model: str, page: int, named: int, verified: int, repeat: int = 1, **kw: object) -> dict:
    base = {"model": model, "variant": "image", "file": "f.pdf", "sha": "s", "page": page, "repeat": repeat,
            "ok": True, "named": named, "verified": verified, "spacing_only": 0, "uncertain": 0,
            "labels": [], "verified_labels": [], "cost_usd": 0.1}  # fmt: skip
    return base | kw


def text(calls: list[dict], **kw: object) -> str:
    return "\n".join(format_report(calls, **kw))  # type: ignore[arg-type]


def test_every_rate_has_a_spread_beside_it_and_one_repeat_says_so() -> None:
    out = text([call("m1", 1, 10, 9)])
    assert "span verify rate" in out and "spread n/a (1 repeat)" in out


def test_two_repeats_give_a_spread_in_points() -> None:
    out = text([call("m1", 1, 10, 9, repeat=1), call("m1", 1, 10, 7, repeat=2)])
    assert "±10.0" in out  # 90% and 70%: half the range


def test_there_is_no_single_accuracy_number() -> None:
    assert "accuracy" not in text([call("m1", 1, 10, 9)]).lower()


def test_empty_on_empty_is_not_available_without_confirmed_empty_pages() -> None:
    assert "empty on empty" in text([call("m1", 1, 0, 0)]) and "n/a" in text([call("m1", 1, 0, 0)])


def test_empty_on_empty_counts_only_pages_a_person_confirmed_empty() -> None:
    out = text([call("m1", 1, 0, 0), call("m1", 2, 3, 3)], empty_pages={("f.pdf", 1), ("f.pdf", 2)})
    assert "1/2" in out


def test_a_model_that_never_uses_uncertain_is_said_to_never_use_it() -> None:
    assert "uncertain used: no" in text([call("m1", 1, 4, 4)])
    assert "uncertain used: yes (1 of 1" in text([call("m1", 1, 4, 4, uncertain=2)])


def test_a_failed_call_is_counted_as_failed_and_never_as_an_empty_reading() -> None:
    out = text([call("m1", 1, 4, 4), {"model": "m1", "variant": "image", "file": "f.pdf", "sha": "s",
                                      "page": 2, "repeat": 1, "ok": False, "error": "x", "cost_usd": 0}])  # fmt: skip
    reach = next(x for x in out.splitlines() if x.strip().startswith("reach"))
    assert "failed 1 of 2" in out and "100.0%" in reach  # reach is over the calls that answered


def test_agreement_with_the_current_reader_is_labelled_as_not_truth() -> None:
    labels = ["Row 1", "Row 2"]
    c = call("m1", 2, 2, 2, file="state_guide.pdf", labels=labels, verified_labels=labels)
    out = text([c], key={"state_guide.pdf": ["Row 1", "Row 2", "Row 3"]})
    assert "agreement with current reader" in out and "not truth" in out and "recall 66.7%" in out


def test_the_pages_where_models_differ_most_are_listed_for_labelling() -> None:
    out = text(
        [call("m1", 7, 14, 14), call("m2", 7, 5, 5), call("m1", 8, 10, 10), call("m2", 8, 10, 10)]
    )
    assert "f.pdf p7" in out and "f.pdf p8" not in out


def failed(model: str, page: int, error: str) -> dict:
    return {"model": model, "variant": "image", "file": "f.pdf", "sha": "s", "page": page,
            "repeat": 1, "ok": False, "error": error, "cost_usd": 0}  # fmt: skip


def test_the_screen_counts_off_schema_truncated_and_crashed_calls_apart() -> None:
    """Phase 1 only screens out the broken (owner ruling 2026-12-09): these are free of any notion of
    what a 'class' is, so they are the ones a decision may rest on."""
    out = text([call("m1", 1, 4, 4), failed("m1", 2, "OffSchemaError: extract response is off-schema"),
                failed("m1", 3, "OutputTruncatedError: cut off"), failed("m1", 4, "TimeoutError: slow")])  # fmt: skip
    screen = next(x for x in out.splitlines() if "screen" in x)
    assert "off-schema 1" in screen and "truncated 1" in screen and "crashed 1" in screen


def test_the_screen_counts_pages_with_no_output_and_blank_labels() -> None:
    out = text([call("m1", 1, 0, 0, empty=12), call("m1", 2, 0, 0), call("m1", 3, 5, 5)])
    screen = next(x for x in out.splitlines() if "screen" in x)
    assert "no output on 2 of 3 pages" in screen and "blank labels 12" in screen


def test_the_number_of_named_labels_is_printed_but_marked_as_not_comparable_between_models() -> (
    None
):
    out = text([call("m1", 1, 4, 4)])
    assert "granularity" in out


def test_a_strict_verify_rate_counts_blank_labels_as_failures() -> None:
    """The verify rate leaves blanks out; the strict rate puts them in the denominator as failures."""
    out = text([call("m1", 1, 8, 8, empty=2)])
    strict = next(x for x in out.splitlines() if "blanks as failures" in x)
    assert "80.0%" in strict


def test_conditions_are_reported_apart_from_the_named_classes() -> None:
    """v3: requirement items are counted on their own line and never in `named` (a v2 record has none)."""
    assert "conditions named (not classes): 3" in text([call("m1", 1, 4, 4, condition_items=3)])
    assert "conditions named (not classes): 0" in text([call("m1", 1, 4, 4)])
