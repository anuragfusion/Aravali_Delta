"""legend_entry_codes: a printed line confirmed with SEVERAL line-of-business codes (owner ruling 2026-12-13)

One printed line can name several lines ("GL, BOP, Prop"). A named human may confirm a `lob` entry with
several codes; each is one row here, each an FK to `lines_of_business` (the only list of codes). A child
table, not an array: an FK holds for every element only this way.

- Set once, by a named human, through the SECURITY DEFINER `confirm_lob_entry_codes(entry, codes[],
  reviewer)` (service role only; search_path pg_catalog first, as in 0041). It writes every code here and
  the first one in the entry's `code`, with `confirmed_by`/`confirmed_at`, so the entry reads confirmed
  through every existing check and a single-code `confirm_lob_entry` keeps working unchanged.
- No ingest, agency or API role has INSERT, UPDATE or DELETE. RLS is enabled and forced; the owner (the
  definer) may INSERT only for a `lob` entry whose `code` is still NULL, and nobody may UPDATE or DELETE:
  once the entry is confirmed, its codes cannot change.
- A reader of codes reads only CONFIRMED entries (`code IS NOT NULL`): the entry's `code` plus these rows.
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

TABLE = """
CREATE TABLE legend_entry_codes (
  entry_id UUID NOT NULL REFERENCES document_legend_entries (entry_id),
  code     TEXT NOT NULL REFERENCES lines_of_business (lob_code),
  PRIMARY KEY (entry_id, code)
);
ALTER TABLE legend_entry_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE legend_entry_codes FORCE ROW LEVEL SECURITY;
CREATE POLICY legend_entry_codes_read ON legend_entry_codes FOR SELECT
  TO aravali_global, aravali_service, aravali_owner USING (true);
CREATE POLICY legend_entry_codes_owner_insert ON legend_entry_codes FOR INSERT TO aravali_owner
  WITH CHECK (EXISTS (SELECT 1 FROM document_legend_entries e WHERE e.entry_id = legend_entry_codes.entry_id
                      AND e.kind = 'lob' AND e.code IS NULL));
GRANT SELECT ON legend_entry_codes TO aravali_global, aravali_service
"""

FUNCTION = """
CREATE FUNCTION confirm_lob_entry_codes(p_entry_id uuid, p_codes text[], p_reviewer text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE n int; k text; c text;
BEGIN
  IF p_reviewer IS NULL OR p_reviewer = '' OR p_reviewer <> btrim(p_reviewer) THEN
    RETURN 'no_reviewer';
  END IF;
  IF p_codes IS NULL OR cardinality(p_codes) = 0 OR array_position(p_codes, NULL) IS NOT NULL THEN
    RETURN 'no_codes';
  END IF;
  SELECT kind, code INTO k, c FROM document_legend_entries WHERE entry_id = p_entry_id;
  IF NOT FOUND THEN RETURN 'unknown_entry'; END IF;
  IF k <> 'lob' THEN RETURN 'wrong_kind'; END IF;
  IF c IS NOT NULL THEN RETURN 'already_confirmed'; END IF;
  INSERT INTO legend_entry_codes (entry_id, code)
    SELECT DISTINCT p_entry_id, x FROM unnest(p_codes) AS x;
  UPDATE document_legend_entries
    SET code = p_codes[1], confirmed_by = p_reviewer, confirmed_at = now()
    WHERE entry_id = p_entry_id AND code IS NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n <> 1 THEN RAISE EXCEPTION 'lob entry % was confirmed meanwhile', p_entry_id; END IF;
  RETURN 'confirmed';
END $$
"""
GRANTS = """
REVOKE ALL ON FUNCTION confirm_lob_entry_codes(uuid, text[], text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION confirm_lob_entry_codes(uuid, text[], text) TO aravali_service
"""
REFUSE_DOWNGRADE = """
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM legend_entry_codes) THEN
    RAISE EXCEPTION 'cannot downgrade 0043: confirmed codes exist; they are evidence and are not deleted here';
  END IF;
END $$"""


def _run(sql: str) -> None:
    for stmt in sql.split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip()))


def upgrade() -> None:
    _run(TABLE)
    op.execute(sa.text(FUNCTION))  # one statement: its body holds semicolons
    _run(GRANTS)


def downgrade() -> None:
    op.execute(sa.text(REFUSE_DOWNGRADE))
    op.execute(sa.text("DROP FUNCTION confirm_lob_entry_codes(uuid, text[], text)"))
    op.execute(sa.text("DROP TABLE legend_entry_codes"))  # takes its policies and grants
