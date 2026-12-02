"""grants per role (least privilege). RLS in 0011 narrows rows; grants narrow tables.

  aravali_api      request path: reads content, writes its own request-scoped rows
  aravali_tenant   tenant-ingest worker: writes tenant content; can NEVER write GLOBAL (RLS)
  aravali_global   global-ingest worker: GLOBAL content only (RLS), plus reference data
  aravali_service  ops rows and offboarding: all tables
  aravali_owner    migrations only; owns the tables, subject to FORCE RLS like everyone else
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

ROLES = ["aravali_api", "aravali_tenant", "aravali_global", "aravali_service"]

REFERENCE = [
    "jurisdictions", "jurisdiction_line_rules", "lines_of_business", "class_codes",
    "carrier_groups", "carriers", "carrier_programs", "concepts", "concept_edges",
]
READ_CONTENT = [
    "documents", "chunk_ledger", "vector_store", "carrier_jurisdiction_status",
    "appetite_rows", "underwriting_predicates", "corpus_epochs", "sop_rules",
]
TENANT_READ = [
    "tenants", "tenant_users", "business_units", "tenant_jurisdictions",
    "tenant_carrier_appointments", "tenant_group_members", "tenant_group_sharing",
    "virtual_keys",
]
# Append-only for the request path: it may add rows, never edit or remove evidence.
API_APPEND = [
    "query_traces", "llm_spend", "feedback_events", "captured_interactions", "ingestion_runs",
]
API_WRITE = API_APPEND + ["clients", "submissions", "submission_profiles"]
INGEST_WRITE = [
    "sources_registry", "documents", "chunk_ledger", "vector_store",
    "carrier_jurisdiction_status", "appetite_rows", "underwriting_predicates", "sop_rules",
    "ingestion_runs", "crawl_attempts", "corpus_epochs", "llm_spend",
]
# Ingest roles never DELETE these (invariants 3-5: superseded or retired, never deleted). Only the
# service role removes them, at offboarding.
# Ingest roles may DELETE only rebuildable or registry rows; everything else is superseded or
# withdrawn by insert (invariants 4-5).
MAY_DELETE = ["vector_store", "sources_registry"]
NO_DELETE = [t for t in INGEST_WRITE if t not in MAY_DELETE]
# tenant_groups has no tenant_id (a group is not a tenant), so no RLS can scope it: service only.
EVERYTHING = (
    REFERENCE + READ_CONTENT + TENANT_READ + API_WRITE + INGEST_WRITE + ["audit_log", "tenant_groups"]
)


def _grant(privs: str, tables: list[str], role: str) -> str:
    return f"GRANT {privs} ON {', '.join(sorted(set(tables)))} TO {role};"


def build_up() -> list[str]:
    stmts = [f"GRANT USAGE ON SCHEMA public TO {', '.join(ROLES)};"]
    for role in ("aravali_api", "aravali_tenant"):
        stmts.append(_grant("SELECT", REFERENCE + READ_CONTENT + TENANT_READ + INGEST_WRITE, role))
    stmts.append(_grant("INSERT", API_APPEND, "aravali_api"))
    stmts.append(_grant("INSERT, UPDATE, DELETE", [t for t in API_WRITE if t not in API_APPEND], "aravali_api"))
    stmts.append(_grant("SELECT", API_WRITE, "aravali_api"))
    stmts.append(_grant("INSERT, UPDATE", NO_DELETE, "aravali_tenant"))
    stmts.append(_grant("INSERT, UPDATE, DELETE", MAY_DELETE, "aravali_tenant"))
    stmts.append(_grant("SELECT", API_WRITE, "aravali_tenant"))
    stmts.append(_grant("SELECT, INSERT, UPDATE, DELETE", REFERENCE, "aravali_global"))
    stmts.append(_grant("SELECT, INSERT, UPDATE", NO_DELETE, "aravali_global"))
    stmts.append(_grant("SELECT, INSERT, UPDATE, DELETE", MAY_DELETE, "aravali_global"))
    stmts.append(_grant("SELECT", READ_CONTENT + TENANT_READ, "aravali_global"))
    stmts.append(
        _grant("SELECT, INSERT, UPDATE, DELETE", [t for t in EVERYTHING if t != "audit_log"], "aravali_service")
    )
    stmts.append(_grant("SELECT, INSERT", ["audit_log"], "aravali_service"))  # receipts: append-only
    stmts.append("GRANT EXECUTE ON FUNCTION app_tenant() TO " + ", ".join(ROLES) + ";")
    # Only workers look a run up by id; the request path must not resolve another tenant's run.
    stmts.append("GRANT EXECUTE ON FUNCTION fetch_run_scope(uuid) TO aravali_tenant, aravali_global;")
    return stmts


def upgrade() -> None:
    for stmt in build_up():
        op.execute(sa.text(stmt))


def downgrade() -> None:
    roles = ", ".join(ROLES)
    op.execute(sa.text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {roles}"))
    op.execute(sa.text(f"REVOKE EXECUTE ON FUNCTION fetch_run_scope(uuid), app_tenant() FROM {roles}"))
    op.execute(sa.text(f"REVOKE USAGE ON SCHEMA public FROM {roles}"))
