"""A gap needs two exact checks (docs/07): no applicable established row, and no live chunk whose
scope covers the key. Blocked or unknown scope is `scope_unresolved`, a different code."""

from core.models.resolution import ChunkScope
from core.resolution.gaps import find_gap
from tests.unit.resolution_builders import KEY, st


def chunk(
    coverage="state",
    jurisdictions=("US-TX",),
    *,
    carrier="carrier-A",
    lob=("GL",),
    authority="carrier_published",
):
    return ChunkScope(
        chunk_id="c1", coverage=coverage, jurisdictions=jurisdictions, carrier_id=carrier,
        lob_codes=lob, authority_type=authority,
    )  # fmt: skip


def test_no_row_and_no_chunk_is_no_appetite_established():
    g = find_gap(KEY, [], [])
    assert g.code == "no_appetite_established"


def test_an_established_row_is_not_a_gap():
    assert find_gap(KEY, [st("r", "target")], []) is None


def test_a_row_that_says_unknown_does_not_establish_anything():
    assert find_gap(KEY, [st("r", "unknown")], []).code == "no_appetite_established"


def test_not_applicable_is_an_answer_never_a_gap():
    assert find_gap(KEY, [st("r", "not_applicable")], []) is None


def test_a_live_chunk_covering_the_key_means_prose_may_hold_the_answer():
    # structured extraction covers table rows only, so prose-only appetite is not a gap
    assert find_gap(KEY, [], [chunk()]) is None
    assert find_gap(KEY, [], [chunk("national", ())]) is None


def test_a_chunk_for_another_state_does_not_cover_the_key():
    assert find_gap(KEY, [], [chunk(jurisdictions=("US-OK",))]).code == "no_appetite_established"


def test_only_blocked_or_unknown_scope_is_scope_unresolved():
    g = find_gap(KEY, [], [chunk("unresolved", ())])
    assert g.code == "scope_unresolved"


def test_a_row_with_unresolved_scope_is_not_a_gap_its_verdict_carries_the_qualifier():
    # owner ruling 2026-12-07 (test_resolution_unqualified.py): it says what it writes, minus the states
    row = st("r", "target", coverage="unresolved", jurisdiction=None)
    assert find_gap(KEY, [row], []) is None


def test_a_row_with_unresolved_scope_and_no_value_is_still_scope_unresolved():
    row = st("r", "unknown", coverage="unresolved", jurisdiction=None)
    assert find_gap(KEY, [row], []).code == "scope_unresolved"


def test_a_covering_chunk_beats_scope_unresolved():
    assert find_gap(KEY, [], [chunk("unresolved", ()), chunk()]) is None


def test_the_gap_names_its_subject_key():
    assert find_gap(KEY, [], []).key == KEY


# --- a chunk covers the key only if it is THIS carrier's, this line's and a fact-level source -----


def test_another_carriers_chunk_does_not_hide_the_gap():
    assert find_gap(KEY, [], [chunk(carrier="carrier-B")]).code == "no_appetite_established"


def test_another_lines_chunk_does_not_hide_the_gap():
    assert find_gap(KEY, [], [chunk(lob=("WC",))]).code == "no_appetite_established"


def test_the_agencys_own_sop_prose_is_never_appetite_and_does_not_hide_the_gap():  # invariant 19
    assert find_gap(KEY, [], [chunk(authority="agency_sop")]).code == "no_appetite_established"


def test_a_level2_chunk_for_this_carrier_covers_the_key():
    assert find_gap(KEY, [], [chunk(authority="carrier_to_agency")]) is None


def test_a_covering_chunk_whose_line_is_unknown_is_scope_unresolved_not_a_gap_and_not_coverage():
    # enrichment has not tagged lines yet: it may or may not be this line, and saying either is a guess
    assert find_gap(KEY, [], [chunk(lob=())]).code == "scope_unresolved"


def test_an_untagged_chunk_for_another_state_is_just_not_relevant():
    assert (
        find_gap(KEY, [], [chunk(lob=(), jurisdictions=("US-OK",))]).code
        == "no_appetite_established"
    )


def test_a_matching_chunk_beats_an_untagged_one():
    assert find_gap(KEY, [], [chunk(lob=()), chunk()]) is None
