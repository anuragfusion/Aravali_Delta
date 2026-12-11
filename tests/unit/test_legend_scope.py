from datetime import UTC, datetime
from uuid import uuid4

from core.chunking.signature import Signature
from core.enrichment.legend_scope import NO_LEGEND, level_for_key, level_for_mark, scope_legend
from core.models.legend import StoredLegendEntry

DOC = uuid4()
HINT = "hint-mark"  # a mark that is an image description, not a printed token


def entry(
    mark: str | None,
    wording: str,
    page: int = 1,
    level: str | None = None,
    *,
    kind: str = "legend",
) -> StoredLegendEntry:
    ok = level is not None
    return StoredLegendEntry(
        uuid4(), DOC, page, kind, mark, mark == HINT, wording, wording, level,
        "reviewer-1" if ok else None, datetime(2026, 1, 1, tzinfo=UTC) if ok else None,
    )  # fmt: skip


def test_one_legend_applies_to_every_page_of_the_document() -> None:
    scope = scope_legend([entry("*", "status-1", page=2, level="level-1")])
    assert level_for_mark(scope, "*") == ("level-1", None)


def test_two_wordings_for_one_mark_are_a_conflict_and_the_level_is_unknown() -> None:
    scope = scope_legend(
        [entry("*", "status-1", 2, "level-1"), entry("*", "status-2", 5, "level-2")]
    )
    assert level_for_mark(scope, "*") == (None, "legend_conflict")
    assert set(scope.marks["*"].wordings) == {("status-1", 2), ("status-2", 5)}


def test_two_confirmed_levels_for_one_wording_are_a_conflict() -> None:
    scope = scope_legend(
        [entry("*", "status-1", 2, "level-1"), entry("*", "status-1", 3, "level-2")]
    )
    assert level_for_mark(scope, "*") == (None, "level_conflict")


def test_no_legend_leaves_a_mark_unknown_with_no_legend() -> None:
    scope = scope_legend([])
    assert "*" not in scope.marks
    assert level_for_mark(scope, "*") == (None, NO_LEGEND) == (None, "no_legend")


def test_an_unconfirmed_legend_gives_no_level() -> None:
    scope = scope_legend([entry("*", "status-1")])
    assert level_for_mark(scope, "*") == (None, "unconfirmed")


def test_a_confirmed_legend_gives_its_level() -> None:
    scope = scope_legend([entry("*", "status-1", level="level-1")])
    assert scope.marks["*"].level == "level-1" and scope.marks["*"].reason is None


def test_a_hint_or_missing_mark_is_never_matched_and_is_kept_for_review() -> None:
    hint, none = entry(HINT, "status-1"), entry(None, "status-2")
    scope = scope_legend([hint, none])
    assert scope.marks == {} and scope.unmatched == (hint, none)


def test_heading_entries_are_not_document_wide() -> None:
    scope = scope_legend([entry("*", "status-1", level="level-1", kind="heading")])
    assert scope.marks == {} and scope.unmatched == ()


def test_the_same_wording_on_two_pages_is_not_a_conflict() -> None:
    scope = scope_legend([entry("*", "status-1", 1, "level-1"), entry("*", "status-1", 4)])
    assert level_for_mark(scope, "*") == ("level-1", None)
    assert scope.marks["*"].wordings == (("status-1", 1), ("status-1", 4))


# --- matching by a measured key (a Signature), never by the model's hint text ---------------------
def test_a_hint_text_is_never_used_to_match() -> None:
    hint = entry(HINT, "status-1")
    scope = scope_legend([hint], key_of=lambda e: None)  # nothing measured beside it
    assert scope.marks == {} and scope.unmatched == (hint,)


def test_an_entry_with_a_hint_mark_matches_through_its_measured_swatch() -> None:
    sig = Signature(None, "0058a4", 0.7)
    hint, none = entry(HINT, "status-1", level="level-1"), entry(None, "status-1", 3)
    scope = scope_legend([hint, none], key_of=lambda e: sig)
    assert level_for_key(scope, sig) == ("level-1", None)
    assert scope.unmatched == ()


def test_a_key_that_conflicts_stays_unknown() -> None:
    sig = Signature("■", "41ad49", None)
    scope = scope_legend(
        [entry("a", "status-1", level="level-1"), entry("b", "status-2", level="level-1")],
        key_of=lambda e: sig,
    )
    assert level_for_key(scope, sig) == (None, "legend_conflict")


def test_a_lob_entry_is_never_a_legend_wording_and_never_conflicts() -> None:
    lob = entry(None, "printed-line-1", kind="lob")
    other = entry(None, "printed-line-2", kind="lob")
    scope = scope_legend([lob, other, entry("*", "status-1", level="level-1")])
    assert scope.unmatched == () and list(scope.marks) == ["*"]
    assert level_for_mark(scope, "*") == ("level-1", None)
    assert scope_legend([lob, other]).marks == {} and scope_legend([lob]).unmatched == ()
