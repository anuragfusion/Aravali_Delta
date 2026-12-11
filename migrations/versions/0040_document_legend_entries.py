"""document_legend_entries: what a page's legend or heading says, and the human-confirmed level (ADR 0050)

Per-document data, GLOBAL only. `level` is NULL (unknown) until a NAMED human confirms it, once. The
model and the ingest roles can never set it: ingest gets INSERT on the non-level columns only, no role
has UPDATE or DELETE, and the single path is the SECURITY DEFINER function `confirm_legend_entry`,
executable by the service role. The CHECKs make an invalid state impossible whatever the grants say.
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

LEVELS = "('target','acceptable','restricted','declined','not_applicable','unknown')"
INSERT_COLS = "entry_id, document_id, tenant_id, page, kind, mark, mark_is_hint, wording, evidence"

TABLE = f"""
CREATE TABLE document_legend_entries (
  entry_id     UUID PRIMARY KEY,
  document_id  UUID NOT NULL,
  tenant_id    tenant_id_t NOT NULL CHECK (tenant_id = 'GLOBAL'),
  page         INT NOT NULL CHECK (page >= 1),
  kind         TEXT NOT NULL CHECK (kind IN ('legend','heading')),
  mark         TEXT CHECK (char_length(mark) <= 200),
  mark_is_hint BOOLEAN NOT NULL DEFAULT false,
  wording      TEXT NOT NULL CHECK (btrim(wording) <> '' AND char_length(wording) <= 1000),
  evidence     TEXT NOT NULL CHECK (btrim(evidence) <> ''),
  level        TEXT CHECK (level IN {LEVELS}),
  confirmed_by TEXT CHECK (confirmed_by IS NULL OR btrim(confirmed_by) <> ''),
  confirmed_at TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (document_id, tenant_id) REFERENCES documents (document_id, tenant_id),
  CHECK (NOT mark_is_hint OR mark IS NOT NULL),
  CHECK (kind = 'legend' OR mark IS NULL),
  CHECK ((level IS NULL) = (confirmed_by IS NULL) AND (confirmed_by IS NULL) = (confirmed_at IS NULL)),
  UNIQUE NULLS NOT DISTINCT (document_id, page, kind, mark, wording)
);
ALTER TABLE document_legend_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_legend_entries FORCE ROW LEVEL SECURITY
"""

POLICIES = """
CREATE POLICY document_legend_entries_service ON document_legend_entries FOR ALL TO aravali_service
  USING (true) WITH CHECK (true);
CREATE POLICY document_legend_entries_global ON document_legend_entries FOR ALL TO aravali_global
  USING (tenant_id = 'GLOBAL') WITH CHECK (tenant_id = 'GLOBAL');
CREATE POLICY document_legend_entries_read ON document_legend_entries FOR SELECT
  TO aravali_api, aravali_tenant USING (tenant_id = 'GLOBAL');
CREATE POLICY document_legend_entries_owner_select ON document_legend_entries FOR SELECT
  TO aravali_owner USING (true);
CREATE POLICY document_legend_entries_owner_insert ON document_legend_entries FOR INSERT
  TO aravali_owner WITH CHECK (tenant_id = 'GLOBAL');
CREATE POLICY document_legend_entries_owner_update ON document_legend_entries FOR UPDATE
  TO aravali_owner USING (level IS NULL) WITH CHECK (tenant_id = 'GLOBAL')
"""

GRANTS = f"""
GRANT SELECT ON document_legend_entries TO aravali_api, aravali_tenant, aravali_global, aravali_service;
GRANT INSERT ({INSERT_COLS}) ON document_legend_entries TO aravali_global, aravali_service
"""

FUNCTION = """
CREATE FUNCTION confirm_legend_entry(p_entry_id uuid, p_level text, p_reviewer text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n int;
BEGIN
  IF p_reviewer IS NULL OR p_reviewer = '' OR p_reviewer <> btrim(p_reviewer) THEN
    RETURN 'no_reviewer';
  END IF;
  UPDATE document_legend_entries
    SET level = p_level, confirmed_by = p_reviewer, confirmed_at = now()
    WHERE entry_id = p_entry_id AND level IS NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n = 1 THEN RETURN 'confirmed'; END IF;
  IF EXISTS (SELECT 1 FROM document_legend_entries WHERE entry_id = p_entry_id) THEN
    RETURN 'already_confirmed';
  END IF;
  RETURN 'unknown_entry';
END $$
"""
FUNCTION_GRANTS = """
REVOKE ALL ON FUNCTION confirm_legend_entry(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION confirm_legend_entry(uuid, text, text) TO aravali_service
"""


def _run(sql: str) -> None:
    for stmt in sql.split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip()))


def upgrade() -> None:
    _run(TABLE)
    _run(POLICIES)
    _run(GRANTS)
    op.execute(sa.text(FUNCTION))  # one statement: its body holds semicolons
    _run(FUNCTION_GRANTS)


def downgrade() -> None:
    op.execute(sa.text("DROP FUNCTION confirm_legend_entry(uuid, text, text)"))
    op.execute(sa.text("DROP TABLE document_legend_entries"))  # takes its policies and grants
