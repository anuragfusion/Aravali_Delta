"""A Hartford state guide through the whole job, real parser (ADR 0041). Its classes become appetite rows
for the title's states only, `acceptable` for the three lines page 1 names, with the footer's condition.
Skipped if the samples are absent (ops/fetch_samples.py)."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.reference import upsert_carrier
from core.ingest import run_ingest
from core.models.runs import Queue
from tests.factories import make_source
from tests.ingest_helpers import CountingClassifier, MemStore, deps, start_run

pytestmark = pytest.mark.integration
DIR = Path("tests/fixtures/samples/hartford")
CONDITION = "Certain coverages vary by state and may not be available to all businesses"


async def ingest_guide(
    engines: Any, settings: Settings, name: str, store: MemStore | None = None
) -> Any:
    path = DIR / name
    if not path.exists():
        pytest.skip(f"{name} not fetched: run `uv run python -m ops.fetch_samples`")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        carrier = await upsert_carrier(s, "The Hartford", "US")  # the wording table's key
        source = await make_source(s, "GLOBAL", "carrier_site", carrier)
    store = store if store is not None else MemStore()
    run = await start_run(
        engines, store, tenant="GLOBAL", queue=Queue.GLOBAL, source=source, data=path.read_bytes()
    )
    d = deps(engines, settings, Queue.GLOBAL, store, CountingClassifier())
    assert (await run_ingest(d, run)).outcome == "ok"
    return source


async def rows(engines: Any, source: Any, where: str = "true") -> list[Any]:
    async with plain_session(engines[DbRole.SERVICE]) as s:
        sql = (
            "SELECT a.lob_code, a.jurisdiction_code, a.jurisdiction_mode, a.appetite,"
            " a.provenance->>'footnote', a.page_start, a.provenance->'disclaimers' FROM appetite_rows a"
            " JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
            f" WHERE c.source_id = :s AND c.state = 'live' AND {where}"
        )
        return list((await s.execute(text(sql), {"s": source})).all())


async def test_electricians_in_texas_are_acceptable_for_bop_wc_and_auto(
    engines: Any, settings: Settings
) -> None:
    source = await ingest_guide(engines, settings, "state_appetite_guide_ar_la_ok_tx.pdf")
    got = await rows(
        engines, source, "a.class_label = 'Electricians' AND a.jurisdiction_code = 'US-TX'"
    )
    assert sorted(r[0] for r in got) == ["AUTO", "BOP", "WC"]
    # The footer is on every row of the guide: a disclaimer, stored apart (ADR 0046), not a condition.
    assert {(r[2], r[3], r[4], r[5], tuple(r[6])) for r in got} == {
        ("explicit_inclusion", "acceptable", None, 2, (CONDITION,))
    }


async def test_rows_are_for_the_titles_states_only_and_never_dc(
    engines: Any, settings: Settings
) -> None:
    source = await ingest_guide(engines, settings, "state_appetite_guide_md_va_wv.pdf")
    states = {r[1] for r in await rows(engines, source)}
    assert states == {"US-MD", "US-VA", "US-WV"}  # the document never says DC


async def test_a_guide_for_part_of_new_york_writes_new_york_rows_marked_partial(
    engines: Any, settings: Settings
) -> None:
    """ADR 0043: scoped US-NY (a question about another state never sees it), each row marked
    `partial_jurisdiction` in the title's own words (so it is never confirmed)."""
    source = await ingest_guide(engines, settings, "state_appetite_guide_ny_excludes_nyc.pdf")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (
            await s.execute(
                text(
                    "SELECT DISTINCT a.jurisdiction_code, a.provenance->'conditions' FROM appetite_rows a"
                    " JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
                    " WHERE c.source_id = :s AND c.state = 'live'"
                ),
                {"s": source},
            )
        ).all()
    assert [(j, list(c)) for j, c in got] == [
        ("US-NY", [{"kind": "partial_jurisdiction", "text": "New York State (excludes NYC)"}])
    ]


async def test_a_restriction_printed_in_a_class_label_is_stored_as_a_condition(
    engines: Any, settings: Settings
) -> None:
    source = await ingest_guide(engines, settings, "state_appetite_guide_ca.pdf")
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (
            await s.execute(
                text(
                    "SELECT a.lob_code, a.provenance->>'label_raw', a.provenance->'conditions'"
                    " FROM appetite_rows a JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
                    " WHERE c.source_id = :s AND a.class_label = 'Floor Covering Stores'"
                ),
                {"s": source},
            )
        ).all()
    assert sorted(r[0] for r in got) == ["AUTO", "BOP", "WC"]
    assert {(r[1], str(r[2])) for r in got} == {
        (
            "Floor Covering Stores (Excl General Liability)",
            str([{"kind": "restriction", "text": "Excl General Liability"}]),
        )
    }


async def test_re_enriching_the_new_york_guides_gives_partial_rows(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dev check ADR 0043 could not make: rows written before the New York scope existed are
    re-enriched from the stored bytes (ADR 0044). The old enrichment is the one that found no scope.
    The halt is lifted here only because this test is about the result, not the review."""
    import core.enrichment.run as run_mod
    import core.enrichment.version as ev
    from core.ingest_trigger import start_re_enrich
    from tests.g2c_release_helpers import Enqueued

    found = run_mod.find_doc_scope
    monkeypatch.setattr(run_mod, "find_doc_scope", lambda chunks, ref, ctx: None)
    store = MemStore()
    source = await ingest_guide(engines, settings, "state_appetite_guide_nyc.pdf", store)
    assert {r[1] for r in await rows(engines, source)} == {None}  # what dev holds today
    monkeypatch.setattr(run_mod, "find_doc_scope", found)
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", "e-test-next")
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    lifted = settings.model_copy(update={"halt_fraction": 1.0})
    d = deps(engines, lifted, Queue.GLOBAL, store, CountingClassifier())
    assert (await run_ingest(d, started.run_id)).outcome == "ok"
    async with plain_session(engines[DbRole.SERVICE]) as s:
        got = (
            await s.execute(
                text(
                    "SELECT DISTINCT a.jurisdiction_code, a.provenance->'conditions' FROM appetite_rows a"
                    " JOIN chunk_ledger c ON c.chunk_id = a.source_chunk_id"
                    " WHERE c.source_id = :s AND c.state = 'live'"
                ),
                {"s": source},
            )
        ).all()
    assert [(j, list(c)) for j, c in got] == [
        ("US-NY", [{"kind": "partial_jurisdiction", "text": "New York City"}])
    ]


async def test_rows_written_before_conditions_are_marked_not_superseded(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dev, 2026-12-08: Hartford CA halted 96 of 102 on rows a re-baseline kept from before c3 (no
    `conditions` key) against a re-enrichment writing `conditions: []`. The same answers, so it does
    not halt and supersedes nothing; and the old rows' provenance is not rewritten in place (the
    fence, ADR 0044). The halt is NOT lifted: not halting is part of what this proves."""
    import core.enrichment.version as ev
    from core.ingest_trigger import start_re_enrich
    from tests.g2c_release_helpers import Enqueued, q

    store = MemStore()
    source = await ingest_guide(engines, settings, "state_appetite_guide_ar_la_ok_tx.pdf", store)
    old = await q(engines, "UPDATE appetite_rows SET provenance = provenance - 'conditions'"
                  " WHERE source_chunk_id IN (SELECT chunk_id FROM chunk_ledger WHERE source_id = :s)"
                  " AND provenance->'conditions' = '[]'::jsonb RETURNING appetite_row_id",
                  s=source)  # fmt: skip
    assert len(old) > 100
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", "e-test-next")
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    d = deps(engines, settings, Queue.GLOBAL, store, CountingClassifier())
    result = await run_ingest(d, started.run_id)
    assert (result.outcome, result.inserted, result.retired) == ("ok", 0, 0)
    stale = await q(engines, "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'live'"
                    " AND enrichment_version IS DISTINCT FROM 'e-test-next'", s=source)  # fmt: skip
    kept = await q(engines, "SELECT count(*) FROM appetite_rows WHERE appetite_row_id = ANY(:ids)"
                   " AND NOT provenance ? 'conditions'", ids=[r for (r,) in old])  # fmt: skip
    assert (stale[0][0], kept[0][0]) == (0, len(old))


@pytest.mark.parametrize("enabled", [False, True], ids=["classifier_off", "classifier_on"])
async def test_re_enrich_never_erases_classifier_output_it_did_not_rerun(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    """Dev, 2026-12-08: CNA halted 67 of 78 and Chubb retry1 superseded 6 because a re-enrich with the
    classifier off wrote no tier-3 output over chunks the classifier had tagged. A model's output is not
    deterministic: re-asking it would supersede on noise even with it on. Re-enrich carries it and
    never calls the model; re-running it is its own decision (ADR 0044)."""
    import core.enrichment.version as ev
    from core.ingest_trigger import start_re_enrich
    from tests.g2c_release_helpers import Enqueued, q

    on = settings.model_copy(update={"classify_enabled": True})
    store = MemStore()
    source = await ingest_guide(engines, on, "state_appetite_guide_ar_la_ok_tx.pdf", store)
    tagged = "SELECT count(*) FROM chunk_ledger WHERE source_id = :s AND state = 'live'" \
             " AND provenance->'document_kind'->>'method' = 'classifier' AND document_kind IS NOT NULL"  # fmt: skip
    (before,) = (await q(engines, tagged, s=source))[0]
    assert before > 0
    monkeypatch.setattr(ev, "ENRICHMENT_VERSION", "e-test-next")
    started = await start_re_enrich(engines[DbRole.SERVICE], Enqueued(), source, "re_enrich")
    model = CountingClassifier()
    d = deps(engines, settings, Queue.GLOBAL, store, model)  # the helper turns the classifier on
    d.settings = d.settings.model_copy(update={"classify_enabled": enabled})
    result = await run_ingest(d, started.run_id)
    assert (result.outcome, result.inserted, result.retired) == ("ok", 0, 0)
    assert model.calls == []
    assert (await q(engines, tagged, s=source))[0][0] == before
