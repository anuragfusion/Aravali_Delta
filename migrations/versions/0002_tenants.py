"""tenants, including the reserved GLOBAL row

Created before everything else because every tenant_id column references it. docs/01's load order
lists carrier and content first, but their tenant_id foreign keys need this table (ADR 0010).
The GLOBAL row exists so the FKs hold; offboarding refuses to run against it (Phase G).
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE tenants (
  tenant_id    tenant_id_t PRIMARY KEY,
  name         TEXT NOT NULL,
  country      CHAR(2) CHECK (country IN ('US','CA')),
  status       TEXT NOT NULL CHECK (status IN ('active','suspended','offboarding','offboarded')),
  kms_key_id   TEXT,
  settings     JSONB NOT NULL DEFAULT '{}'::jsonb,
  onboarded_at TIMESTAMPTZ NOT NULL,
  CHECK (tenant_id <> 'GLOBAL' OR status = 'active')
);
INSERT INTO tenants (tenant_id, name, country, status, onboarded_at)
VALUES ('GLOBAL', 'GLOBAL', NULL, 'active', now());
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE tenants CASCADE"))
