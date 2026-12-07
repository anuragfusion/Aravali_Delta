"""/readyz must fail when the reference tables `make seed` fills are empty. Found on real data: the dev
database was migrated but never seeded, `lines_of_business` was empty, and the first real ingest died on a
foreign key. Fake-data tests never see this because they insert their own `TEST_LOB`."""

from typing import Any

import httpx
import pytest
from sqlalchemy import text

from core.config.settings import DbRole, Settings
from core.db import plain_session
from core.db.health import REFERENCE_TABLES, fetch_empty_reference_tables
from tests.fakes import FakeLitellm, make_app

pytestmark = pytest.mark.integration


async def test_a_seeded_database_has_no_empty_reference_table(engines: Any) -> None:
    assert await fetch_empty_reference_tables(engines[DbRole.API], REFERENCE_TABLES) == []


async def test_an_empty_reference_table_is_named(engines: Any) -> None:
    async with plain_session(engines[DbRole.OWNER]) as s:
        await s.execute(text("CREATE TABLE IF NOT EXISTS zz_ready_probe (x int)"))
        await s.execute(text("GRANT SELECT ON zz_ready_probe TO aravali_api"))
    try:
        got = await fetch_empty_reference_tables(
            engines[DbRole.API], ("jurisdictions", "zz_ready_probe")
        )
        assert got == ["zz_ready_probe"]
    finally:
        async with plain_session(engines[DbRole.OWNER]) as s:
            await s.execute(text("DROP TABLE IF EXISTS zz_ready_probe"))


async def test_readyz_is_503_and_says_what_is_empty_and_how_to_fix_it(
    settings: Settings, engines: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.routes.health as health

    async def empty(_engine: Any, _tables: Any = None) -> list[str]:
        return ["lines_of_business"]

    monkeypatch.setattr(health, "fetch_empty_reference_tables", empty)
    app = make_app(settings, FakeLitellm())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        res = await c.get("/readyz")
    await app.state.engine.dispose()
    assert res.status_code == 503
    assert res.json() == {
        "status": "not_ready",
        "empty_reference_tables": ["lines_of_business"],
        "hint": "run `make seed`",
    }


async def test_readyz_is_ready_on_a_seeded_database(settings: Settings, engines: Any) -> None:
    app = make_app(settings, FakeLitellm())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        res = await c.get("/readyz")
    await app.state.engine.dispose()
    assert (res.status_code, res.json()) == (200, {"status": "ready"})
