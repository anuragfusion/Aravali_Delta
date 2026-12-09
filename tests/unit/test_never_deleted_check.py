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

| Phase | Test | Due when |
|---|---|---|
| G | `test_later` | `core/**/*.py` :: `class Later` |
| D/E | `test_both` | `core/onto/[!_]*.py` :: `.` |
| H | `test_far`, `test_farther` | `core/**/*.py` :: `[A-Z]+\\s+shared` |

## Another section

| X | `test_not_in_the_list` |
"""
HAVE = {"test_one", "test_two", "test_three"}


def run(have: set[str], root: Path) -> list[str]:
    return nd.check(DOC, have, nd.code_present(root))


def code(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)


def test_a_listed_test_that_exists_passes(tmp_path: Path) -> None:
    assert run(HAVE, tmp_path) == []


def test_a_listed_test_that_is_missing_fails_and_names_it(tmp_path: Path) -> None:
    (p,) = run({"test_one", "test_three"}, tmp_path)
    assert "test_two" in p


def test_an_ellipsis_or_text_outside_the_table_is_not_a_test_name() -> None:
    assert nd.parse(DOC).required == {"test_one", "test_two", "test_three"}


def test_a_planned_test_whose_code_does_not_exist_may_be_missing(tmp_path: Path) -> None:
    code(tmp_path, "core/a.py", "x = 1\n")
    assert run(HAVE, tmp_path) == []


def test_a_planned_test_is_due_the_moment_its_code_exists_whatever_the_plan_says(
    tmp_path: Path,
) -> None:
    """The gate reads the code, not a hand-written phase line: no PLAN.md exists in this tree."""
    code(tmp_path, "core/a.py", "class Later:\n    pass\n")
    (p,) = run(HAVE, tmp_path)
    assert "test_later" in p and "write it" in p


def test_an_empty_package_does_not_make_a_test_due_but_a_module_in_it_does(
    tmp_path: Path,
) -> None:
    code(tmp_path, "core/onto/__init__.py", "")
    assert run(HAVE, tmp_path) == []
    code(tmp_path, "core/onto/expand.py", "def expand(): ...\n")
    (p,) = run(HAVE, tmp_path)
    assert "test_both" in p


def test_a_row_with_two_tests_makes_both_due(tmp_path: Path) -> None:
    code(tmp_path, "core/db/q.py", "SELECT 1 FROM shared\n")
    problems = run(HAVE, tmp_path)
    assert any("test_far " in p for p in problems) and any("test_farther" in p for p in problems)


def test_a_planned_test_that_already_exists_must_move_into_the_table(tmp_path: Path) -> None:
    problems = run(HAVE | {"test_far", "test_farther"}, tmp_path)
    assert len(problems) == 2 and all("move" in p for p in problems)


def test_a_planned_row_naming_no_code_is_a_failure_not_a_pass(tmp_path: Path) -> None:
    doc = DOC.replace("| `core/**/*.py` :: `class Later` |", "|")
    (p,) = nd.check(doc, HAVE, nd.code_present(tmp_path))
    assert "test_later" in p and "no code" in p


def test_test_names_are_read_from_def_and_async_def(tmp_path: Path) -> None:
    (tmp_path / "test_x.py").write_text(
        "def test_a():\n    pass\n\nasync def test_b():\n    pass\n"
    )
    (tmp_path / "other.py").write_text("# def test_in_a_comment():\n")
    assert nd.existing_tests(tmp_path) == {"test_a", "test_b"}


def test_the_real_repo_passes() -> None:
    assert nd.main(".") == 0


def test_the_real_gate_would_fire_on_the_level2_code_if_its_tests_vanished() -> None:
    """The mutation: with the level-2 tests gone from the table's reach, the live level-2 code makes
    them due. Proved on the real doc by moving them back into Planned."""
    doc = Path("docs/13-isolation.md").read_text()
    row = "| H | `test_level2_never_auto_promotes_to_global`"
    assert row in doc
    mutated = doc.replace(
        row,
        "### Planned\n\n| H | `test_level2_unconfirmed_is_quarantined` | `core/models/ingest.py` :: "
        "`carrier_to_agency` |\n" + row,
        1,
    )
    mutated = mutated.replace("### Planned: not yet written", "", 1)
    out = nd.check(
        mutated,
        nd.existing_tests(Path("tests")) - {"test_level2_unconfirmed_is_quarantined"},
        nd.code_present(Path(".")),
    )
    assert any("test_level2_unconfirmed_is_quarantined" in p for p in out)
