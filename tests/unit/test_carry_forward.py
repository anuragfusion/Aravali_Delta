"""Carry-forward of confirmations to a reissued document (ADR 0050 addendum): a PROPOSAL only.

Synthetic wordings and ids only (carrier-A style). The matcher is pure: no database, no model.
"""

from datetime import UTC, datetime
from uuid import UUID

from core.enrichment.carry_forward import Known, propose
from core.models.legend import StoredLegendEntry

AT = datetime(2026, 12, 1, tzinfo=UTC)


def known(kind: str, wording: str, values: tuple[str, ...], mark: str | None = None) -> Known:
    return Known(kind, mark, wording, values, "anurag", AT)


def new(n: int, kind: str, wording: str, mark: str | None = None, by: str | None = None
        ) -> StoredLegendEntry:  # fmt: skip
    return StoredLegendEntry(UUID(int=n), UUID(int=99), 1, kind, mark, False, wording, "ev",
                             None, by, None)  # fmt: skip


def test_the_same_wording_is_proposed_with_the_old_level_and_who_confirmed_it() -> None:
    got = propose(
        [known("legend", "Status one", ("target",), "*")], [new(1, "legend", "Status one", "*")]
    )
    assert [(p.entry_id.int, p.kind, p.values, p.confirmed_by) for p in got] == [
        (1, "legend", ("target",), "anurag")]  # fmt: skip


def test_case_spacing_and_a_trailing_star_do_not_change_the_match() -> None:
    got = propose([known("lob", "Line  ONE*", ("L1",))], [new(1, "lob", "line one")])
    assert [p.values for p in got] == [("L1",)]


def test_a_changed_wording_gets_no_proposal() -> None:
    assert propose([known("legend", "Status one", ("target",), "*")],
                   [new(1, "legend", "Status one plus", "*")]) == []  # fmt: skip


def test_a_different_mark_or_kind_gets_no_proposal() -> None:
    old = [known("legend", "Status one", ("target",), "*")]
    assert (
        propose(old, [new(1, "legend", "Status one", "+"), new(2, "lob", "Status one", "*")]) == []
    )


def test_two_old_confirmations_that_disagree_give_no_proposal() -> None:
    old = [
        known("legend", "Status one", ("target",), "*"),
        known("legend", "status one", ("declined",), "*"),
    ]
    assert propose(old, [new(1, "legend", "Status one", "*")]) == []


def test_two_old_confirmations_that_agree_give_one_proposal() -> None:
    old = [known("lob", "Line one", ("L1", "L2")), known("lob", "line one", ("L2", "L1"))]
    assert [p.values for p in propose(old, [new(1, "lob", "Line one")])] == [("L1", "L2")]


def test_an_already_confirmed_new_entry_is_never_proposed() -> None:
    assert (
        propose([known("lob", "Line one", ("L1",))], [new(1, "lob", "Line one", by="anurag")]) == []
    )


def test_headings_stay_manual() -> None:
    assert (
        propose([known("heading", "Section one", ("target",))], [new(1, "heading", "Section one")])
        == []
    )


def test_nothing_old_means_nothing_proposed() -> None:
    assert propose([], [new(1, "legend", "Status one", "*")]) == []
