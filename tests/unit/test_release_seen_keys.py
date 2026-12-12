"""The release compares exactly the counts the halt recorded (invariant 3). Pure."""

from core.models.release import ABSENCE_KEYS, COUNT_KEYS, seen_keys


def test_a_delta_halt_is_compared_on_every_count() -> None:
    proposed = {"to_embed": 3, "to_touch": 10, "replaced": 2, "absent": 9, "live": 21}
    assert seen_keys(proposed) == COUNT_KEYS


def test_a_confirming_crawls_halt_is_compared_on_what_it_recorded() -> None:
    assert seen_keys({"absent": 14, "live": 20}) == ABSENCE_KEYS


def test_anything_else_falls_back_to_every_count_so_a_missing_one_is_drift() -> None:
    assert seen_keys({"absent": 14}) == COUNT_KEYS
    assert seen_keys({"absent": 14, "live": 20, "replaced": 1}) == COUNT_KEYS
    assert seen_keys({}) == COUNT_KEYS
