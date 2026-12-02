"""tenant side: users, business units, licences, appointments, groups, clients, submissions

Licence != appointment != line of authority. All three are modelled; conflating them produces
answers that are legally wrong. Tier 3 lands in submission_profiles, never in the vector store.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SHARE = (
    "('sop_carrier_preference','sop_class_restriction','sop_binding_rule',"
    "'sop_submission_workflow','sop_service_standard','sop_compliance_rule')"
)

UP = f"""
CREATE TABLE business_units (
  business_unit_id UUID PRIMARY KEY,
  tenant_id        tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  name             TEXT NOT NULL,
  UNIQUE (business_unit_id, tenant_id)
);
CREATE TABLE tenant_users (
  tenant_id        tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  user_sub         TEXT NOT NULL,
  role             TEXT NOT NULL,
  business_unit_id UUID,
  PRIMARY KEY (tenant_id, user_sub),
  FOREIGN KEY (business_unit_id, tenant_id) REFERENCES business_units (business_unit_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
CREATE TABLE tenant_jurisdictions (
  licence_id        UUID PRIMARY KEY,
  tenant_id         tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  jurisdiction_code TEXT NOT NULL REFERENCES jurisdictions (code),
  licence_type      TEXT NOT NULL,
  loa_codes         TEXT[] NOT NULL DEFAULT '{{}}',
  surplus_lines     BOOLEAN,
  effective_from    DATE,
  effective_to      DATE,
  CHECK (tenant_id <> 'GLOBAL')
);
CREATE TABLE tenant_carrier_appointments (
  appointment_id    UUID PRIMARY KEY,
  tenant_id         tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  carrier_id        UUID NOT NULL REFERENCES carriers (carrier_id),
  jurisdiction_code TEXT NOT NULL REFERENCES jurisdictions (code),
  appointment_type  TEXT NOT NULL CHECK (appointment_type IN ('direct','wholesaler','mga')),
  loa_codes         TEXT[] NOT NULL DEFAULT '{{}}',
  effective_from    DATE,
  effective_to      DATE,
  CHECK (tenant_id <> 'GLOBAL')
);

CREATE TABLE tenant_groups (
  group_id UUID PRIMARY KEY,
  name     TEXT NOT NULL
);
CREATE TABLE tenant_group_members (
  group_id  UUID NOT NULL REFERENCES tenant_groups (group_id),
  tenant_id tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  PRIMARY KEY (group_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
-- Sharing is OFF by default and explicit per content kind. commission_rule and
-- carrier_to_agency are not in the set: sharing them is the leak invariant 10 forbids.
CREATE TABLE tenant_group_sharing (
  group_id     UUID NOT NULL REFERENCES tenant_groups (group_id),
  tenant_id    tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  content_kind TEXT NOT NULL CHECK (content_kind IN {SHARE}),
  enabled      BOOLEAN NOT NULL DEFAULT FALSE,
  PRIMARY KEY (group_id, tenant_id, content_kind),
  CHECK (tenant_id <> 'GLOBAL')
);

CREATE TABLE clients (
  client_id UUID PRIMARY KEY,
  tenant_id tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  name      TEXT NOT NULL,
  UNIQUE (client_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
CREATE TABLE submissions (
  submission_id UUID PRIMARY KEY,
  tenant_id     tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  client_id     UUID NOT NULL,
  status        TEXT NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL,
  UNIQUE (submission_id, tenant_id),
  FOREIGN KEY (client_id, tenant_id) REFERENCES clients (client_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
-- Extracted facts only: class, jurisdictions, revenue, payroll, TIV, years, loss summary.
-- Never free text from the document.
CREATE TABLE submission_profiles (
  profile_id    UUID PRIMARY KEY,
  tenant_id     tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  submission_id UUID NOT NULL,
  version       INT NOT NULL,
  facts         JSONB NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL,
  UNIQUE (submission_id, version),
  FOREIGN KEY (submission_id, tenant_id) REFERENCES submissions (submission_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
"""

TABLES = (
    "submission_profiles, submissions, clients, tenant_group_sharing, tenant_group_members, "
    "tenant_groups, tenant_carrier_appointments, tenant_jurisdictions, tenant_users, business_units"
)


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(f"DROP TABLE {TABLES} CASCADE"))
