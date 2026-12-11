"""document_legend_entries: kind 'lob' and the human-confirmed line-of-business `code` (ADR 0050 addendum)

A lob entry is the line a section PRINTS (text copied from the page). `level` stays for levels; the
confirmed line goes in the separate `code`, a FK to lines_of_business: the reference table is the only
list of codes. Set once by a named human through SECURITY DEFINER `confirm_lob_entry`; the ingest roles
still insert the non-level columns only (`code` is not in their column grant). The CHECKs make a lob with
a level, a legend with a code, or a half-confirmed row impossible whatever the grants say.
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

T = "document_legend_entries"
OLD_CONFIRMED = "CHECK ((level IS NULL) = (confirmed_by IS NULL) AND (confirmed_by IS NULL) = (confirmed_at IS NULL))"
NEW_CONFIRMED = (
    "CHECK ((COALESCE(level, code) IS NULL) = (confirmed_by IS NULL) "
    "AND (confirmed_by IS NULL) = (confirmed_at IS NULL))"
)


def _drop_check_like(pattern: str) -> str:
    """Drop the one unnamed CHECK on the table whose definition matches (0040 left them unnamed)."""
    return f"""
DO $$ DECLARE c text; BEGIN
  SELECT conname INTO STRICT c FROM pg_constraint
   WHERE conrelid = '{T}'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '{pattern}';
  EXECUTE format('ALTER TABLE {T} DROP CONSTRAINT %I', c);
END $$"""


# 0040 used `public, pg_temp`. These functions are SECURITY DEFINER, so pg_catalog goes FIRST (and
# pg_temp last): no object in `public` or a temp schema can shadow a built-in the body calls.
SEARCH_PATH = "pg_catalog, public, pg_temp"
OLD_SEARCH_PATH = "public, pg_temp"  # what the downgrade restores


def _function(guard: str, search_path: str = SEARCH_PATH) -> str:
    return f"""
CREATE OR REPLACE FUNCTION confirm_legend_entry(p_entry_id uuid, p_level text, p_reviewer text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = {search_path} AS $$
DECLARE n int;
BEGIN
  IF p_reviewer IS NULL OR p_reviewer = '' OR p_reviewer <> btrim(p_reviewer) THEN
    RETURN 'no_reviewer';
  END IF;{guard}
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


LEGEND_GUARD = """
  IF EXISTS (SELECT 1 FROM document_legend_entries WHERE entry_id = p_entry_id AND kind = 'lob') THEN
    RETURN 'wrong_kind';
  END IF;"""

LOB_FUNCTION = f"""
CREATE FUNCTION confirm_lob_entry(p_entry_id uuid, p_code text, p_reviewer text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = {SEARCH_PATH} AS $$
DECLARE n int; k text;
BEGIN
  IF p_reviewer IS NULL OR p_reviewer = '' OR p_reviewer <> btrim(p_reviewer) THEN
    RETURN 'no_reviewer';
  END IF;
  SELECT kind INTO k FROM document_legend_entries WHERE entry_id = p_entry_id;
  IF NOT FOUND THEN RETURN 'unknown_entry'; END IF;
  IF k <> 'lob' THEN RETURN 'wrong_kind'; END IF;
  UPDATE document_legend_entries
    SET code = p_code, confirmed_by = p_reviewer, confirmed_at = now()
    WHERE entry_id = p_entry_id AND code IS NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n = 1 THEN RETURN 'confirmed'; END IF;
  RETURN 'already_confirmed';
END $$
"""
LOB_GRANTS = """
REVOKE ALL ON FUNCTION confirm_lob_entry(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION confirm_lob_entry(uuid, text, text) TO aravali_service
"""

REFUSE_DOWNGRADE = f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {T} WHERE kind = 'lob') THEN
    RAISE EXCEPTION 'cannot downgrade 0041: lob entries exist; they are evidence and are not deleted here';
  END IF;
END $$"""


def _run(sql: str) -> None:
    for stmt in sql.split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip()))


def upgrade() -> None:
    op.execute(sa.text(f"ALTER TABLE {T} DROP CONSTRAINT {T}_kind_check"))
    op.execute(sa.text(_drop_check_like("%confirmed_by IS NULL%confirmed_at IS NULL%")))
    op.execute(
        sa.text(f"ALTER TABLE {T} ADD COLUMN code TEXT REFERENCES lines_of_business (lob_code)")
    )
    op.execute(
        sa.text(
            f"ALTER TABLE {T} ADD CONSTRAINT {T}_kind_check CHECK (kind IN ('legend','heading','lob'))"
        )
    )
    op.execute(
        sa.text(
            f"ALTER TABLE {T} ADD CONSTRAINT {T}_code_only_on_lob CHECK (kind = 'lob' OR code IS NULL)"
        )
    )
    op.execute(
        sa.text(
            f"ALTER TABLE {T} ADD CONSTRAINT {T}_lob_has_no_level CHECK (kind <> 'lob' OR level IS NULL)"
        )
    )
    op.execute(
        sa.text(
            f"ALTER TABLE {T} ADD CONSTRAINT {T}_level_or_code CHECK (level IS NULL OR code IS NULL)"
        )
    )
    op.execute(sa.text(f"ALTER TABLE {T} ADD CONSTRAINT {T}_confirmed_together {NEW_CONFIRMED}"))
    op.execute(sa.text(f"DROP POLICY {T}_owner_update ON {T}"))
    op.execute(
        sa.text(
            f"CREATE POLICY {T}_owner_update ON {T} FOR UPDATE TO aravali_owner "
            "USING (level IS NULL AND code IS NULL) WITH CHECK (tenant_id = 'GLOBAL')"
        )
    )
    op.execute(sa.text(_function(LEGEND_GUARD)))
    op.execute(sa.text(LOB_FUNCTION))
    _run(LOB_GRANTS)


def downgrade() -> None:
    op.execute(sa.text(REFUSE_DOWNGRADE))
    op.execute(sa.text("DROP FUNCTION confirm_lob_entry(uuid, text, text)"))
    op.execute(sa.text(_function("", OLD_SEARCH_PATH)))
    op.execute(sa.text(f"DROP POLICY {T}_owner_update ON {T}"))
    op.execute(
        sa.text(
            f"CREATE POLICY {T}_owner_update ON {T} FOR UPDATE TO aravali_owner "
            "USING (level IS NULL) WITH CHECK (tenant_id = 'GLOBAL')"
        )
    )
    for c in (
        "confirmed_together",
        "level_or_code",
        "lob_has_no_level",
        "code_only_on_lob",
        "kind_check",
    ):
        op.execute(sa.text(f"ALTER TABLE {T} DROP CONSTRAINT {T}_{c}"))
    op.execute(sa.text(f"ALTER TABLE {T} DROP COLUMN code"))
    op.execute(
        sa.text(
            f"ALTER TABLE {T} ADD CONSTRAINT {T}_kind_check CHECK (kind IN ('legend','heading'))"
        )
    )
    op.execute(sa.text(f"ALTER TABLE {T} ADD {OLD_CONFIRMED}"))
