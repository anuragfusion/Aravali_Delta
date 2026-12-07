"""The classifier is off by default (ADR 0035): nothing reads its tags and it quarantined real text."""

from dataclasses import replace

import pytest

from core.enrichment.run import Env, KnownHashes, enrich_all
from tests.unit.test_classifier import Fake, chunks, env
from tests.unit.test_settings import build_settings

pytestmark = pytest.mark.unit


def test_the_classifier_is_off_unless_someone_turns_it_on() -> None:
    assert build_settings().classify_enabled is False


async def test_a_disabled_classifier_makes_no_call_and_every_chunk_stays_live() -> None:
    cs = [replace(c, chunk_kind="prose") for c in chunks(25)]
    gw = Fake()
    out = await enrich_all(cs, KnownHashes(), Env(gw, env(gw).ref, env(gw).ctx, None, 20, False))
    assert gw.calls == []
    assert not any(c.is_quarantined for c in out)
    assert all(c.document_kind is None and c.conditionality is None for c in out)
    assert all("document_kind" not in c.provenance for c in out)


async def test_a_disabled_classifier_still_runs_tiers_one_and_two() -> None:
    cs, gw = chunks(2, text="Texas - GL: Preferred."), Fake()
    on = await enrich_all(cs, KnownHashes(), env(gw))
    off = await enrich_all(cs, KnownHashes(), Env(gw, env(gw).ref, env(gw).ctx, None, 20, False))
    for a, b in zip(on, off, strict=True):  # same deterministic fields, only the tags differ
        assert (a.jurisdiction_mode, a.jurisdictions, a.is_quarantined) == (
            b.jurisdiction_mode,
            b.jurisdictions,
            b.is_quarantined,
        )


async def test_an_enabled_classifier_still_classifies() -> None:
    gw = Fake()
    out = await enrich_all(chunks(3), KnownHashes(), env(gw))
    assert gw.calls == [3] and all(c.document_kind == "appetite" for c in out)
