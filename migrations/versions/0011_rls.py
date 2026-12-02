"""row-level security: ENABLE + FORCE on every tenant table, fail-closed policies

Rules (docs/13):
- FORCE ROW LEVEL SECURITY: a table owner bypasses RLS without it, and migrations run as owner.
- app_tenant() RAISES when app.tenant_id is unset, empty, GLOBAL or malformed. It never returns
  NULL and never defaults to GLOBAL. An agency context can therefore never be 'GLOBAL' at the DB.
- Read may include GLOBAL; write never does (WITH CHECK excludes it) for the agency roles.
- aravali_global touches GLOBAL rows only. aravali_service is the explicit all-access role.
- Ops tables (sources_registry, ingestion_runs, ...) are NOT readable as GLOBAL by agencies:
  that would expose auth-walled portal URLs and halted diffs.
- Group sharing (app.group_scopes) is set by the session helper but no policy uses it until
  Phase H, where its test lives.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

AGENCY = "aravali_api, aravali_tenant"

# GLOBAL is readable by every agency: this is knowledge, not operations.
CONTENT = [
    "documents", "chunk_ledger", "vector_store", "carrier_jurisdiction_status",
    "appetite_rows", "underwriting_predicates", "corpus_epochs",
]
# Readable and writable only by the owning tenant.
TENANT_ONLY = [
    "sop_rules", "tenant_users", "business_units", "tenant_jurisdictions",
    "tenant_carrier_appointments", "tenant_group_members", "tenant_group_sharing", "clients",
    "submissions", "submission_profiles", "captured_interactions", "feedback_events",
    "query_traces", "llm_spend", "virtual_keys", "ingestion_runs", "crawl_attempts",
    "sources_registry",
]
SERVICE_ONLY = ["audit_log"]
ALL_RLS = CONTENT + TENANT_ONLY + SERVICE_ONLY + ["tenants"]

FUNCTIONS = """
CREATE FUNCTION app_tenant() RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE v text := NULLIF(current_setting('app.tenant_id', true), '');
BEGIN
  IF v IS NULL THEN
    RAISE EXCEPTION 'app.tenant_id is not set' USING ERRCODE = '42501';
  END IF;
  IF v = 'GLOBAL' OR v !~ '^agy_[a-z0-9]+$' THEN
    RAISE EXCEPTION 'app.tenant_id must be an agency id' USING ERRCODE = '42501';
  END IF;
  RETURN v;
END $$;

-- A worker must read its scope BEFORE it can set a tenant context, so this one lookup by run id
-- runs as the owner (see the owner policy below) and returns scope only, never run content.
CREATE FUNCTION fetch_run_scope(p_run_id uuid)
RETURNS TABLE (tenant_id text, queue text, trace_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT r.tenant_id::text, r.queue, r.trace_id FROM ingestion_runs r WHERE r.run_id = p_run_id
$$;
REVOKE ALL ON FUNCTION fetch_run_scope(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_tenant() FROM PUBLIC;
"""


def _enable(table: str) -> str:
    return f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; ALTER TABLE {table} FORCE ROW LEVEL SECURITY;"


def _service(table: str) -> str:
    return (
        f"CREATE POLICY {table}_service ON {table} FOR ALL TO aravali_service "
        f"USING (true) WITH CHECK (true);"
    )


def _global(table: str) -> str:
    return (
        f"CREATE POLICY {table}_global ON {table} FOR ALL TO aravali_global "
        f"USING (tenant_id = 'GLOBAL') WITH CHECK (tenant_id = 'GLOBAL');"
    )


def _content(table: str) -> str:
    return (
        f"CREATE POLICY {table}_read ON {table} FOR SELECT TO {AGENCY} "
        f"USING (tenant_id = app_tenant() OR tenant_id = 'GLOBAL');"
        f"CREATE POLICY {table}_write ON {table} FOR ALL TO {AGENCY} "
        f"USING (tenant_id = app_tenant() AND tenant_id <> 'GLOBAL') "
        f"WITH CHECK (tenant_id = app_tenant() AND tenant_id <> 'GLOBAL');"
    )


def _tenant_only(table: str) -> str:
    return (
        f"CREATE POLICY {table}_tenant ON {table} FOR ALL TO {AGENCY} "
        f"USING (tenant_id = app_tenant()) "
        f"WITH CHECK (tenant_id = app_tenant() AND tenant_id <> 'GLOBAL');"
    )


def build_up() -> list[str]:
    stmts = [FUNCTIONS]
    stmts += [_enable(t) for t in ALL_RLS]
    stmts += [_service(t) for t in ALL_RLS]
    stmts += [_global(t) for t in CONTENT + TENANT_ONLY]
    stmts += [_content(t) for t in CONTENT]
    stmts += [_tenant_only(t) for t in TENANT_ONLY]
    stmts.append(
        f"CREATE POLICY tenants_own ON tenants FOR SELECT TO {AGENCY} USING (tenant_id = app_tenant());"
    )
    stmts.append(
        "CREATE POLICY ingestion_runs_owner_lookup ON ingestion_runs FOR SELECT TO aravali_owner USING (true);"
    )
    return stmts


DROP_POLICIES = """
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT schemaname, tablename, policyname FROM pg_policies WHERE schemaname = 'public' LOOP
    EXECUTE format('DROP POLICY %I ON %I.%I', r.policyname, r.schemaname, r.tablename);
  END LOOP;
END $$;
"""


def upgrade() -> None:
    for stmt in build_up():
        op.execute(sa.text(stmt))


def downgrade() -> None:
    op.execute(sa.text(DROP_POLICIES))
    for table in ALL_RLS:
        op.execute(sa.text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY"))
    op.execute(sa.text("DROP FUNCTION fetch_run_scope(uuid); DROP FUNCTION app_tenant();"))
