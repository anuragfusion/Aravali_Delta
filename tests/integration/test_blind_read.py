"""`--blind` (ADR 0058 T6): the backfill and preview tools read a source that is NOT switched, as if it
were, without switching it. The source, its pattern rows and live ingest are untouched.

Real guide and its REAL recorded replies, replayed (no model). The pattern rows are SYNTHETIC, as in
test_reader_switch: they are not a claim about the document.
"""

from typing import Any

import pytest

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.repositories.sources import fetch_source
from ops.backfill_reader_entries import backfill_source, load_reading
from ops.switch_preview import preview_source
from tests.integration.test_reader_ingest import world
from tests.integration.test_reader_switch import (
    _samples,  # noqa: F401  # the skip when the sample guides are absent
    by_extractor,
    store_recorded_replies,
    synthetic_drafts,
)

pytestmark = pytest.mark.integration


async def test_blind_reads_an_unswitched_pattern_source_and_leaves_it_unswitched(
    engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    synthetic_drafts(monkeypatch)
    w = await world(engines, settings)
    assert (await w.ingest()).outcome == "ok"
    before = await w.rows()
    await store_recorded_replies(w)
    eng = engines[DbRole.GLOBAL]
    shut = await backfill_source(eng, w.store, w.deps.settings, w.source, write=False)
    assert shut == "gate closed"  # without --blind: the pattern rows keep the gate closed
    got = await backfill_source(eng, w.store, w.deps.settings, w.source, write=False, blind=True)
    assert not isinstance(got, str), got
    loaded = await load_reading(eng, w.store, w.deps.settings, w.source, blind=True)
    assert not isinstance(loaded, str) and not any(c.appetite for c in loaded.chunks)
    assert isinstance(await preview_source(eng, w.store, w.deps.settings, w.source), str)  # gate
    assert not isinstance(await preview_source(eng, w.store, w.deps.settings, w.source, True), str)
    async with plain_session(eng) as s:
        source = await fetch_source(s, w.source)
    assert source is not None and not source.reader_switched
    assert by_extractor(await w.rows()) == by_extractor(before) == {"pattern": 3}
