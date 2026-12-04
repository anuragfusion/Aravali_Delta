"""The known residual risk of `app.tenant_id` (docs/13-isolation.md, ADR 0029). NEVER DELETED.

Row-level security reads a session setting, and any SQL running as the app role can change it. So the
database alone cannot stop a query that sets it. What does stop that is the repository rule: no SQL
outside `core/db/`. The first test pins the risk so nobody mistakes the boundary for stronger than it
is; the second pins the control that makes the risk reviewable.
"""

import re
from pathlib import Path

import pytest
from sqlalchemy import text

from core.config.settings import DbRole
from core.db import plain_session, tenant_session
from core.models.context import TenantContext
from tests.factories import make_chain, make_tenant

pytestmark = pytest.mark.isolation

ROOT = Path(__file__).resolve().parents[2]


async def test_a_raw_set_config_inside_a_session_does_move_the_tenant(engines: dict) -> None:  # type: ignore[type-arg]
    """CHARACTERISATION, not a requirement. If the database ever refuses this (a locked setting, a
    signed context), flip the assertion: the risk is then closed and ADR 0029 says so."""
    async with plain_session(engines[DbRole.SERVICE]) as s:
        a, b = await make_tenant(s), await make_tenant(s)
        _, _, theirs = await make_chain(s, b)
    ctx = TenantContext(a)
    async with tenant_session(engines[DbRole.API], ctx) as s:
        own = await s.execute(
            text("SELECT count(*) FROM chunk_ledger WHERE chunk_id = :c"), {"c": theirs}
        )
        assert own.scalar() == 0  # before: tenant A cannot see tenant B's chunk
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": b})
        moved = await s.execute(
            text("SELECT count(*) FROM chunk_ledger WHERE chunk_id = :c"), {"c": theirs}
        )
        assert moved.scalar() == 1  # after a raw statement: it can


SQL_ONLY_IN_DB = re.compile(
    r"app\.tenant_id|app\.group_scopes|set_config\(|SET\s+LOCAL|SET\s+ROLE|SET\s+SESSION|\.execute\(",
    re.IGNORECASE,
)


def test_only_core_db_can_run_sql_or_touch_the_tenant_setting() -> None:
    """The control that makes the residual risk a reviewed surface: the attack path is exactly the
    repositories (plus `core/db/session.py`, which sets the setting)."""
    offenders = []
    for top in ("api", "worker", "core"):
        for path in (ROOT / top).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith("core/db/"):
                continue
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if SQL_ONLY_IN_DB.search(line) and not line.lstrip().startswith("#"):
                    offenders.append(f"{rel}:{n}: {line.strip()[:80]}")
    assert not offenders, "\n".join(offenders)
