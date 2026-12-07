"""A gap needs two exact checks (docs/07): no applicable established row, and no live chunk whose
scope covers the key. Blocked or unknown scope is `scope_unresolved`, a different code."""

from core.models.resolution import ChunkScope
from core.resolution.gaps import find_gap
from tests.unit.resolution_builders import KEY, st


def chunk(coverage="state", jurisdictions=("US-TX",)):
    return ChunkScope(chunk_id="c1", coverage=coverage, jurisdictions=jurisdictions)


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


def test_a_row_with_unresolved_scope_is_also_scope_unresolved():
    row = st("r", "target", coverage="unresolved", jurisdiction=None)
    assert find_gap(KEY, [row], []).code == "scope_unresolved"


def test_a_covering_chunk_beats_scope_unresolved():
    assert find_gap(KEY, [], [chunk("unresolved", ()), chunk()]) is None


def test_the_gap_names_its_subject_key():
    assert find_gap(KEY, [], []).key == KEY
