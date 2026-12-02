"""the request path sees only LIVE facts (invariant 19, ADR 0012)

A quarantined level-2 fact still stores rank 50 (the CHECK is unchanged), so any query that
forgot `state = 'live'` would rank an unreviewed fact. Row-level security now hides non-live
facts from the request role, so resolution cannot read them even by mistake. The tenant worker
still sees all of its own rows: it is the one that quarantines, reviews and promotes them.
Predicates are hidden with their parent appetite row.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

FACTS = ("carrier_jurisdiction_status", "appetite_rows")
SCOPE = "(tenant_id = app_tenant() OR tenant_id = 'GLOBAL')"
OWN = "tenant_id = app_tenant() AND tenant_id <> 'GLOBAL'"


def _up(table: str) -> list[str]:
    return [
        f"DROP POLICY {table}_read ON {table}",
        f"DROP POLICY {table}_write ON {table}",
        f"CREATE POLICY {table}_api_read ON {table} FOR SELECT TO aravali_api "
        f"USING ({SCOPE} AND state = 'live')",
        f"CREATE POLICY {table}_worker_read ON {table} FOR SELECT TO aravali_tenant USING {SCOPE}",
        f"CREATE POLICY {table}_worker_write ON {table} FOR ALL TO aravali_tenant "
        f"USING ({OWN}) WITH CHECK ({OWN})",
    ]


PREDICATES = [
    "DROP POLICY underwriting_predicates_read ON underwriting_predicates",
    "DROP POLICY underwriting_predicates_write ON underwriting_predicates",
    f"CREATE POLICY underwriting_predicates_api_read ON underwriting_predicates FOR SELECT "
    f"TO aravali_api USING ({SCOPE} AND EXISTS (SELECT 1 FROM appetite_rows a WHERE "
    f"a.appetite_row_id = underwriting_predicates.appetite_row_id AND a.tenant_id = "
    f"underwriting_predicates.tenant_id AND a.state = 'live'))",
    f"CREATE POLICY underwriting_predicates_worker_read ON underwriting_predicates FOR SELECT "
    f"TO aravali_tenant USING {SCOPE}",
    f"CREATE POLICY underwriting_predicates_worker_write ON underwriting_predicates FOR ALL "
    f"TO aravali_tenant USING ({OWN}) WITH CHECK ({OWN})",
]


def upgrade() -> None:
    for table in FACTS:
        for stmt in _up(table):
            op.execute(sa.text(stmt))
    for stmt in PREDICATES:
        op.execute(sa.text(stmt))


def downgrade() -> None:
    for table in (*FACTS, "underwriting_predicates"):
        for suffix in ("api_read", "worker_read", "worker_write"):
            op.execute(sa.text(f"DROP POLICY {table}_{suffix} ON {table}"))
        op.execute(
            sa.text(
                f"CREATE POLICY {table}_read ON {table} FOR SELECT TO aravali_api, aravali_tenant "
                f"USING {SCOPE}"
            )
        )
        op.execute(
            sa.text(
                f"CREATE POLICY {table}_write ON {table} FOR ALL TO aravali_api, aravali_tenant "
                f"USING ({OWN}) WITH CHECK ({OWN})"
            )
        )
