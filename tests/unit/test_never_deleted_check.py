"""docs/13's list of never-deleted tests is enforced, not aspirational: a listed test must exist, and a
planned one must exist once its phase is done (CLAUDE.md §6)."""

from pathlib import Path

from ops.checks import never_deleted as nd

DOC = """## The suite — never deleted once written

| Phase | Test |
|---|---|
| A | `test_one`, `test_two` (invariant 1) |
| B | `…includes_other` and `test_three` |

### Planned: not yet written

| Phase | Test |
|---|---|
| G | `test_later` |
| D/E | `test_both` |
| H | `test_far` |

## Another section

| X | `test_not_in_the_list` |
"""
PLAN = "**Phases done (read by `ops/checks/never_deleted.py`):** A, B, E1\n"


def run(have: set[str], plan: str = PLAN) -> list[str]:
    return nd.check(DOC, plan, have)


def test_a_listed_test_that_exists_passes() -> None:
    assert run({"test_one", "test_two", "test_three"}) == []


def test_a_listed_test_that_is_missing_fails_and_names_it() -> None:
    (p,) = run({"test_one", "test_three"})
    assert "test_two" in p


def test_an_ellipsis_or_text_outside_the_table_is_not_a_test_name() -> None:
    assert nd.parse(DOC).required == {"test_one", "test_two", "test_three"}


def test_a_planned_test_of_a_phase_not_done_may_be_missing() -> None:
    assert run({"test_one", "test_two", "test_three"}) == []


def test_a_planned_test_of_a_done_phase_must_exist() -> None:
    plan = "**Phases done (read by `ops/checks/never_deleted.py`):** A, B, G\n"
    (p,) = run({"test_one", "test_two", "test_three"}, plan)
    assert "test_later" in p


def test_a_two_phase_tag_is_due_only_when_both_are_done() -> None:
    have = {"test_one", "test_two", "test_three"}
    assert run(have, "**Phases done (x):** A, D\n") == []
    (p,) = run(have, "**Phases done (x):** A, D, E\n")
    assert "test_both" in p


def test_a_planned_test_that_already_exists_must_move_into_the_table() -> None:
    (p,) = run({"test_one", "test_two", "test_three", "test_far"})
    assert "test_far" in p and "move" in p


def test_phase_e1_is_not_phase_e() -> None:
    assert nd.done_phases("**Phases done (x):** A, E1") == {"A", "E1"}


def test_test_names_are_read_from_def_and_async_def(tmp_path: Path) -> None:
    (tmp_path / "test_x.py").write_text(
        "def test_a():\n    pass\n\nasync def test_b():\n    pass\n"
    )
    (tmp_path / "other.py").write_text("# def test_in_a_comment():\n")
    assert nd.existing_tests(tmp_path) == {"test_a", "test_b"}


def test_no_done_line_in_the_plan_is_a_failure_not_a_pass() -> None:
    (p,) = run({"test_one", "test_two", "test_three"}, "no such line")
    assert "Phases done" in p


def test_the_real_repo_passes() -> None:
    assert nd.main(".") == 0
