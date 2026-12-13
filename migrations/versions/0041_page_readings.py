"""page_readings: a model's reading of one carrier page or one document's outline (ADR 0056)

Kept so a page is read once per reader version, and so a re-derivation never calls a model.
- GLOBAL only (CHECK): tenant documents are never read (invariant 16, ruling R5); no default tenant
- one row per (tenant, kind, page_key, reader_version, read_no): a second write of the same key is
  ignored by the repository (ON CONFLICT DO NOTHING), the first reading stays
- RLS ENABLE + FORCE; the service role and the global worker only; no UPDATE or DELETE for the
  worker (a reading is never rewritten); no agency role sees it
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE page_readings (
  reading_id      UUID PRIMARY KEY,
  tenant_id       tenant_id_t NOT NULL CHECK (tenant_id::text = 'GLOBAL'),
  kind            TEXT NOT NULL CHECK (kind IN ('outline', 'page')),
  page_key        TEXT NOT NULL CHECK (length(page_key) = 64),
  read_no         SMALLINT NOT NULL CHECK (read_no BETWEEN 1 AND 4),
  reader_version  TEXT NOT NULL CHECK (length(reader_version) BETWEEN 1 AND 40),
  reading         JSONB NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL,
  UNIQUE (tenant_id, kind, page_key, reader_version, read_no)
);

ALTER TABLE page_readings ENABLE ROW LEVEL SECURITY;
ALTER TABLE page_readings FORCE ROW LEVEL SECURITY;
CREATE POLICY page_readings_service ON page_readings FOR ALL TO aravali_service
  USING (true) WITH CHECK (true);
CREATE POLICY page_readings_global ON page_readings FOR ALL TO aravali_global
  USING (tenant_id = 'GLOBAL') WITH CHECK (tenant_id = 'GLOBAL');

GRANT SELECT, INSERT ON page_readings TO aravali_global;
GRANT SELECT, INSERT, DELETE ON page_readings TO aravali_service;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE page_readings"))
