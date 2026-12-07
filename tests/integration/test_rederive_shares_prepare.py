"""One derive path for the worker and the re-derivation (Phase G2c review)."""

from typing import Any

import pytest
import pytest_asyncio

import core.ingest as ingest_mod
from core.config.settings import Settings
from core.rederive import rederive_diff
from tests.g2c_release_helpers import Halted, halt_a_source, read_pdf_from

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def h(engines: Any, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Halted:
    return await halt_a_source(engines, settings, read_pdf_from(monkeypatch))


async def test_rederive_and_ingest_derive_the_same_diff(
    h: Halted, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = ingest_mod.derive_chunks

    async def spy(*a: Any, **k: Any) -> Any:
        calls.append(1)
        return await real(*a, **k)

    monkeypatch.setattr(ingest_mod, "derive_chunks", spy)
    now = await rederive_diff(h.deps.engine, h.store, settings, h.run)
    assert calls == [1]  # the one function the worker's prepare step also calls
    seen = {k: h.proposed[k] for k in ("to_embed", "to_touch", "replaced", "absent", "live")}
    assert {
        k: now.counts[k] for k in seen
    } == seen  # what the worker proposed, the re-derivation reads
