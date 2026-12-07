"""Pure helpers of core/retrieve_all.py: truncation keeps what resolution found, a cited chunk that has
since been retired is marked and not dropped, and a chunk says why its carrier has no placement."""

from uuid import uuid4

from core.models.resolution import Gap, MultiState, SubjectKey
from core.models.resolve import Resolution, Truncated
from core.retrieve_all import Evidence, evidence_of, placement_note, with_truncation


def test_truncation_keeps_the_gaps_and_the_skip_reason():
    gap = Gap("no_appetite_established", SubjectKey("c", "US-TX", None, "x"))
    r = with_truncation(Resolution({}, None, None, (gap,)), matched=25, resolved=20)
    assert (r.truncated, r.gaps) == (Truncated(25, 20), (gap,))


def test_nothing_is_added_when_nothing_was_cut():
    r = Resolution({}, "no_class_label")
    assert with_truncation(r, matched=3, resolved=3) == r
    assert with_truncation(r, matched=None, resolved=3) == r


def test_a_cited_chunk_that_is_no_longer_live_is_marked_retired_never_dropped():
    live, gone = uuid4(), uuid4()
    got = evidence_of({"s1": str(live), "s2": str(gone)}, {live: "HIT"})
    assert got == {"s1": Evidence(live, "HIT"), "s2": Evidence(gone, None)}


def placed(*carriers: str) -> Resolution:
    ms = MultiState(
        (),
        {c: {"US-TX": "writes"} for c in carriers},
        {},
        {},
        ("US-TX",),
        (),
        (),
        (),
        (),
        (),
        "request",
    )
    return Resolution({"GL": ms})


def test_a_chunk_with_no_carrier_says_no_carrier():
    assert placement_note(None, Resolution({})) == ("not_evaluated", "no_carrier")


def test_a_carrier_that_was_resolved_says_so_and_points_at_resolution():
    assert placement_note("c1", placed("c1")) == ("resolved", None)


def test_a_carrier_cut_by_the_cap_says_truncated():
    r = Resolution(placed("c1").by_lob, None, Truncated(25, 20))
    assert placement_note("c9", r) == ("not_evaluated", "truncated")


def test_any_other_carrier_is_outside_resolution():
    assert placement_note("c9", Resolution({}, "no_class_label")) == (
        "not_evaluated",
        "outside_resolution",
    )
    assert placement_note("c9", placed("c1")) == ("not_evaluated", "outside_resolution")
