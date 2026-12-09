"""Re-enrich and enrich-retry, the pure parts (ADR 0044): matching a re-reading of the stored bytes to
the ledger, the refusals, and the retry schedule. Hashes and slots are fictitious."""

from datetime import timedelta
from uuid import uuid4

import pytest

from core.hashing.re_enrich import match, refusal, retry_delay
from core.models.ingest import IncomingChunk, LiveChunk, Versions

pytestmark = pytest.mark.unit
NOW = Versions("p1", "n1")
OTHER = Versions("p2", "n1")


def held(slot: str, h: str, *, absent: Versions | None = None) -> LiveChunk:
    return LiveChunk(
        uuid4(), uuid4(), h, slot, 1, 1 if absent else 0, None,
        absent.parser if absent else None, absent.normaliser if absent else None,
    )  # fmt: skip


def read(slot: str, h: str) -> IncomingChunk:
    return IncomingChunk(h, slot, "Path", "Path", 0, "text", 1, "table_row", "carrier_published")


def test_the_same_reading_pairs_every_live_chunk() -> None:
    live = [held("a|1", "h1"), held("b|1", "h2")]
    m = match(live, [], frozenset(), [read("a|1", "h1"), read("b|1", "h2")], NOW)
    assert m is not None and [(c.slot_key, i) for c, i in m.live] == [("a|1", 0), ("b|1", 1)]


def test_a_differing_content_is_refused_not_re_enriched() -> None:
    """The guard that proves the parse gave the same chunks: otherwise a re-baseline comes first."""
    assert match([held("a|1", "h1")], [], frozenset(), [read("a|1", "CHANGED")], NOW) is None


def test_a_chunk_the_reading_does_not_hold_is_refused() -> None:
    assert match([], [], frozenset(), [read("a|1", "h1")], NOW) is None


def test_a_key_printed_twice_is_paired_twice() -> None:
    """One hash, two slots (docs/02 slot_key): each copy is its own chunk."""
    live = [held("k|1", "h"), held("k|2", "h")]
    m = match(live, [], frozenset(), [read("k|1", "h"), read("k|2", "h")], NOW)
    assert m is not None and sorted(c.slot_key for c, _ in m.live) == ["k|1", "k|2"]


def test_a_chunk_already_recorded_absent_under_these_versions_is_left_alone() -> None:
    """Waiting for its confirming crawl: not in this reading, and that is already known."""
    live = [held("a|1", "h1"), held("gone|1", "h9", absent=NOW)]
    m = match(live, [], frozenset(), [read("a|1", "h1")], NOW)
    assert m is not None and [c.slot_key for c, _ in m.live] == ["a|1"]


def test_a_chunk_absent_under_another_version_means_the_content_differs() -> None:
    live = [held("a|1", "h1"), held("gone|1", "h9", absent=OTHER)]
    assert match(live, [], frozenset(), [read("a|1", "h1")], NOW) is None


def test_a_chunk_quarantined_because_enrichment_failed_is_a_retry() -> None:
    failed = held("a|1", "h1")
    m = match([], [failed], frozenset(), [read("a|1", "h1")], NOW)
    assert m is not None and m.live == () and m.retry == ((failed, 0),)


def test_a_retry_names_the_live_predecessor_it_would_replace() -> None:
    """A replacement whose enrichment failed left its predecessor live and stale (invariant 3)."""
    old, failed = held("a|1", "h-old"), held("a|1", "h-new")
    m = match([old], [failed], frozenset(), [read("a|1", "h-new")], NOW)
    assert m is not None and m.retry == ((failed, 0),) and m.displaced == {"a|1": old}


def test_a_chunk_quarantined_for_good_is_left_as_the_crawl_left_it() -> None:
    m = match([], [], frozenset({"h1"}), [read("a|1", "h1")], NOW)
    assert m is not None and m.live == () and m.retry == ()


def _refused(**kw: object) -> str | None:
    args: dict[str, object] = {
        "mode": "re_enrich", "status": "active", "latest_raw": "r1", "raw": "r1",
        "last": NOW, "now": NOW,
    } | kw  # fmt: skip
    return refusal(**args)  # type: ignore[arg-type]


def test_re_enrich_is_allowed_on_the_same_bytes_under_the_same_versions() -> None:
    assert _refused() is None


def test_re_enrich_refuses_a_halted_source() -> None:
    assert _refused(status="halted") == "re_enrich_source_halted"


def test_re_enrich_refuses_a_disabled_source() -> None:
    assert _refused(status="disabled") == "re_enrich_source_disabled"


def test_re_enrich_refuses_a_source_with_no_document() -> None:
    assert _refused(latest_raw=None) == "re_enrich_no_document"


def test_re_enrich_refuses_changed_bytes() -> None:
    assert _refused(raw="r2") == "re_enrich_bytes_changed"


def test_re_enrich_refuses_changed_versions() -> None:
    """A new parser reads other chunks: that is a re-baseline's job, first."""
    assert _refused(now=OTHER) == "re_enrich_versions_differ"


def test_a_refusal_names_its_mode() -> None:
    assert _refused(mode="enrich_retry", status="halted") == "enrich_retry_source_halted"


BASE = timedelta(minutes=15)


def test_retry_waits_longer_each_attempt() -> None:
    waits = [retry_delay(n, BASE, 5) for n in (1, 2, 3)]
    assert waits == [BASE * 2, BASE * 4, BASE * 8]


def test_after_n_attempts_a_chunk_goes_to_review() -> None:
    assert retry_delay(4, BASE, 5) == BASE * 16 and retry_delay(5, BASE, 5) is None


# What a row's enrichment wrote is compared the way its reader reads it (ADR 0044, "Compared as read").
OLD_ROW = {"lob": "BOP", "label": "Row 7", "prov": {"evidence": "Row 7 | BOP", "footnote": "f"}}


def _with(prov: dict[str, object]) -> dict[str, object]:
    return OLD_ROW | {"prov": OLD_ROW["prov"] | prov}  # type: ignore[operator]


def test_a_row_written_before_conditions_compares_equal_to_empty_conditions() -> None:
    """No `conditions` key and `conditions: []` both mean "no conditions" to the one reader, so a
    re-enrich that writes `[]` over a row written before c3 changes nothing and supersedes nothing."""
    from core.db.repositories.re_enrich import row_form

    assert row_form(OLD_ROW) == row_form(_with({"conditions": []}))


def test_a_real_condition_still_compares_different() -> None:
    from core.db.repositories.re_enrich import row_form

    restricted = _with(
        {"conditions": [{"kind": "restriction", "text": "Excl GL", "statement_ids": []}]}
    )
    assert row_form(OLD_ROW) != row_form(restricted)


def test_no_key_but_conditions_is_read_absent_as_empty() -> None:
    """The tripwire for the list: absent-vs-empty holds for `conditions` alone. A second key needs its
    own reason in ADR 0044, then a change to this test."""
    from core.db.repositories.re_enrich import row_form

    for key in ("footnote", "raw_label", "evidence"):
        missing = {"lob": "BOP", "label": "Row 7", "prov": {}}
        assert row_form(missing) != row_form(missing | {"prov": {key: ""}}), key
        assert row_form(missing) != row_form(missing | {"prov": {key: []}}), key


def test_provenance_conditions_has_one_reader() -> None:
    """`stored_conditions` is the contract: rows written before c3 have no key, so `prov["conditions"]`
    raises on them. Any other read of the key in the application is a second path."""
    import re
    from pathlib import Path

    read = re.compile(r"""\[\s*["']conditions["']\s*\]|\.get\(\s*["']conditions["']""")
    root = Path(__file__).resolve().parents[2]
    found = [
        str(p.relative_to(root))
        for pkg in ("core", "api", "worker", "ops")
        for p in (root / pkg).rglob("*.py")
        if read.search(p.read_text())
    ]
    assert found == ["core/db/repositories/appetite.py"]


# Re-enrich re-derives only the deterministic tiers; what a model wrote is carried (ADR 0044).
def _p(value: object, method: str) -> dict[str, object]:
    return {"value": value, "method": method, "confidence": 1.0, "evidence_span": "e"}


def test_re_enrich_carries_what_a_model_wrote_and_rederives_the_rest() -> None:
    from dataclasses import replace

    from core.enrichment.run import carry_model_output

    new = replace(
        read("a|1", "h1"),
        provenance={"jurisdiction_mode": _p("explicit_inclusion", "pattern")},
    )
    held = {
        "dk": "appetite", "cond": False,
        "prov": {
            "jurisdiction_mode": _p("unknown", "pattern"),  # deterministic: re-derived, not carried
            "document_kind": _p("appetite", "classifier"),
            "polarity": _p("target", "classifier"),
            "conditionality": _p(False, "classifier"),
        },
    }  # fmt: skip
    out = carry_model_output(new, held)
    assert out.provenance["jurisdiction_mode"]["value"] == "explicit_inclusion"
    assert {k: v["value"] for k, v in out.provenance.items() if k != "jurisdiction_mode"} == {
        "document_kind": "appetite", "polarity": "target", "conditionality": False,
    }  # fmt: skip
    assert (out.document_kind, out.conditionality) == ("appetite", False)


def test_only_deterministic_and_pattern_output_is_rederived() -> None:
    """The carried set is every method that is not code: a model's ("classifier", "llm") and a
    person's ("human"). A new method lands carried unless it is named deterministic here."""
    from typing import get_args

    from core.enrichment.provenance import CARRIED, Method

    assert set(get_args(Method)) - CARRIED == {"deterministic", "pattern"}


def test_the_batch_runner_stops_at_the_first_run_that_changes_anything() -> None:
    """The guard is code, not discipline: 6 Chubb chunks were superseded, 2026-12-08, by an `ok` run
    the batch did not stop for (the check was after the batch)."""
    from ops.rebaseline import stop_reason

    r = uuid4()
    assert stop_reason({r: ("ok", None)}, {r: (0, 0, 0)}) is None
    assert (
        stop_reason({r: ("ok", None)}, {r: (6, 6, 0)}) == f"{r} inserted 6, retired 6, leftovers 0"
    )
    assert (
        stop_reason({r: ("ok", None)}, {r: (0, 1, 0)}) == f"{r} inserted 0, retired 1, leftovers 0"
    )
    # the sweep of quarantined leftovers is a change too: 25 Chubb chunks left `quarantined` on
    # 2026-12-09 in a run that said 0 and 0, and the batch did not stop
    assert (
        stop_reason({r: ("ok", None)}, {r: (0, 0, 25)})
        == f"{r} inserted 0, retired 0, leftovers 25"
    )
    assert stop_reason({r: ("halted", "67 of 78")}, {r: (0, 0, 0)}) == f"{r} halted 67 of 78"
    # a finished run with no recorded counts is unknown, never zero (invariant 17's reading)
    assert stop_reason({r: ("ok", None)}, {r: None}) == f"{r} counts not recorded"
    assert stop_reason({r: ("ok", None)}, {}) == f"{r} counts not recorded"


def test_the_batch_runner_takes_one_source_at_a_time_unless_changes_are_allowed() -> None:
    from ops.rebaseline import parse

    sid = str(uuid4())
    assert parse([sid, "--mode", "re_enrich", "--batch", "6"]).batch == 1
    assert parse([sid, "--batch", "6"]).batch == 1
    assert parse([sid, "--batch", "6", "--allow-changes"]).batch == 6
    assert parse([sid, "--mode", "enrich_retry", "--batch", "6"]).batch == 6  # changes are its job
