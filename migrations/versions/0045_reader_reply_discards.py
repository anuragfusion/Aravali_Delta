"""reader_reply_discards: a stored reader reply leaves the cache only logged, kept whole (ADR 0051 addendum)

A person who sees a stored reply that looks wrong (an empty sections reply on a page the pattern path
wrote rows on) may discard it so that page is read again. The reply is not lost: the SECURITY DEFINER
`discard_reader_reply(raw_hash, page, reader, reader_version, by, reason)` moves it, in ONE statement,
from `reader_replies` into this table with who and why, and returns whether a row was moved.

- `discarded_by` and `reason` are non-empty after trim: a CHECK, so a blank one refuses the whole move.
- No app role gets DELETE on `reader_replies` and no role writes this table directly: the definer
  (the owner, subject to the forced RLS) has a DELETE policy there and an INSERT policy here, nothing
  else. EXECUTE is the service role's only (the ops path a person runs); ingest never discards.
- GLOBAL only, as `reader_replies`: no tenant column, no agency grant. SELECT for the GLOBAL scope
  roles, for review. Nobody may UPDATE or DELETE a discard record.
"""

import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

TABLE = """
CREATE TABLE reader_reply_discards (
  raw_hash       TEXT NOT NULL CHECK (raw_hash ~ '^[0-9a-f]{64}$'),
  page           INT NOT NULL CHECK (page >= 1),
  reader         TEXT NOT NULL CHECK (reader IN ('sections','legend')),
  reader_version TEXT NOT NULL CHECK (btrim(reader_version) <> ''),
  reply          JSONB NOT NULL,
  discarded_by   TEXT NOT NULL CONSTRAINT reader_reply_discards_discarded_by_named
                   CHECK (btrim(discarded_by) <> ''),
  reason         TEXT NOT NULL CONSTRAINT reader_reply_discards_reason_given CHECK (btrim(reason) <> ''),
  discarded_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE reader_reply_discards ENABLE ROW LEVEL SECURITY;
ALTER TABLE reader_reply_discards FORCE ROW LEVEL SECURITY;
CREATE POLICY reader_reply_discards_read ON reader_reply_discards FOR SELECT
  TO aravali_global, aravali_service USING (true);
CREATE POLICY reader_reply_discards_owner_insert ON reader_reply_discards FOR INSERT
  TO aravali_owner WITH CHECK (true);
GRANT SELECT ON reader_reply_discards TO aravali_global, aravali_service;
CREATE POLICY reader_replies_owner_read ON reader_replies FOR SELECT TO aravali_owner USING (true);
CREATE POLICY reader_replies_owner_delete ON reader_replies FOR DELETE TO aravali_owner USING (true)
"""

FUNCTION = """
CREATE FUNCTION discard_reader_reply(p_raw_hash text, p_page int, p_reader text, p_reader_version text,
                                     p_by text, p_reason text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE n int;
BEGIN
  -- one statement: a refused insert (blank by or reason) leaves the reply in the cache
  WITH gone AS (
    DELETE FROM reader_replies
    WHERE raw_hash = p_raw_hash AND page = p_page AND reader = p_reader
      AND reader_version = p_reader_version
    RETURNING raw_hash, page, reader, reader_version, reply
  )
  INSERT INTO reader_reply_discards (raw_hash, page, reader, reader_version, reply, discarded_by, reason)
  SELECT raw_hash, page, reader, reader_version, reply, p_by, p_reason FROM gone;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n = 1;
END $$
"""
GRANTS = """
REVOKE ALL ON FUNCTION discard_reader_reply(text, int, text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION discard_reader_reply(text, int, text, text, text, text) TO aravali_service
"""
REFUSE_DOWNGRADE = """
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM reader_reply_discards) THEN
    RAISE EXCEPTION 'cannot downgrade 0045: discarded replies exist; they are the record and are not deleted here';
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
    op.execute(sa.text("DROP FUNCTION discard_reader_reply(text, int, text, text, text, text)"))
    op.execute(sa.text("DROP POLICY reader_replies_owner_delete ON reader_replies"))
    op.execute(sa.text("DROP POLICY reader_replies_owner_read ON reader_replies"))
    op.execute(sa.text("DROP TABLE reader_reply_discards"))  # takes its policies and grants
