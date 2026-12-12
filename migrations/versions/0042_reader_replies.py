"""reader_replies: a page reader's reply, stored once, keyed by the document bytes (ADR 0051)

The reply is an artifact like the PDF bytes: keyed by `raw_hash` and `reader_version`, never
overwritten. Only GLOBAL carrier documents are read, so there is no tenant column; the agency roles
get no grant at all. The ingest and service roles may INSERT and SELECT; no role has UPDATE or
DELETE. RLS is enabled and forced as a second wall: a later stray grant still reads nothing.
"""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE reader_replies (
  raw_hash       TEXT NOT NULL CHECK (raw_hash ~ '^[0-9a-f]{64}$'),
  page           INT NOT NULL CHECK (page >= 1),
  reader         TEXT NOT NULL CHECK (reader IN ('sections','legend')),
  reader_version TEXT NOT NULL CHECK (btrim(reader_version) <> ''),
  reply          JSONB NOT NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (raw_hash, page, reader, reader_version)
);
ALTER TABLE reader_replies ENABLE ROW LEVEL SECURITY;
ALTER TABLE reader_replies FORCE ROW LEVEL SECURITY;
CREATE POLICY reader_replies_select ON reader_replies FOR SELECT
  TO aravali_global, aravali_service USING (true);
CREATE POLICY reader_replies_insert ON reader_replies FOR INSERT
  TO aravali_global, aravali_service WITH CHECK (true);
GRANT SELECT, INSERT ON reader_replies TO aravali_global, aravali_service
"""


def upgrade() -> None:
    for stmt in SQL.split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip()))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE reader_replies"))  # takes its policies and grants
