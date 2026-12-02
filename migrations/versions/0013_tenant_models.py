"""tenant_models: a tenant's saved models, one active per task (docs/decisions/0011)

No key column, by design: the provider key lives only in LiteLLM, encrypted.
- one ACTIVE model per (tenant, task): partial unique index
- a tenant can never own a GLOBAL row, and cannot reference another tenant's row (composite key)
- RLS ENABLE + FORCE, tenant-only policy; the API role writes, the tenant worker only reads
  (to resolve the alias), the global worker has no access at all (GLOBAL has no BYO)
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE tenant_models (
  model_row_id     UUID PRIMARY KEY,
  tenant_id        tenant_id_t NOT NULL REFERENCES tenants(tenant_id),
  task             TEXT NOT NULL CHECK (task IN ('extract', 'classify')),
  catalog_id       TEXT NOT NULL,
  label            TEXT NOT NULL CHECK (length(label) BETWEEN 1 AND 80),
  alias            TEXT NOT NULL UNIQUE,
  litellm_model_id TEXT NOT NULL,
  is_active        BOOLEAN NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL,
  verified_at      TIMESTAMPTZ NOT NULL,
  CHECK (tenant_id::text <> 'GLOBAL'),
  UNIQUE (model_row_id, tenant_id)
);
CREATE UNIQUE INDEX tenant_models_one_active ON tenant_models (tenant_id, task) WHERE is_active;
CREATE INDEX tenant_models_tenant ON tenant_models (tenant_id, task);

ALTER TABLE tenant_models ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_models FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_models_service ON tenant_models FOR ALL TO aravali_service
  USING (true) WITH CHECK (true);
CREATE POLICY tenant_models_tenant ON tenant_models FOR ALL TO aravali_api, aravali_tenant
  USING (tenant_id = app_tenant())
  WITH CHECK (tenant_id = app_tenant() AND tenant_id <> 'GLOBAL');

GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_models TO aravali_api, aravali_service;
GRANT SELECT ON tenant_models TO aravali_tenant;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE tenant_models"))
