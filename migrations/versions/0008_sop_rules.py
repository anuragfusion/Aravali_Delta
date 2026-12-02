"""sop_rules: one row per rule. Defined here and nowhere else.

SOPs supersede, never edit in place. A tenant-only table: a GLOBAL row cannot exist.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE sop_rules (
  rule_id          UUID PRIMARY KEY,
  tenant_id        tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  chunk_id         UUID NOT NULL,
  sop_kind         TEXT NOT NULL CHECK (sop_kind IN
                     ('carrier_preference','class_restriction','commission_rule','binding_rule',
                      'submission_workflow','service_standard','compliance_rule')),
  directive        TEXT NOT NULL CHECK (directive IN ('prohibit','prefer','require','warn')),
  rule_text        TEXT NOT NULL,
  reason           TEXT,
  carrier_id       UUID REFERENCES carriers (carrier_id),
  lob_codes        TEXT[] NOT NULL DEFAULT '{}',
  class_codes      TEXT[] NOT NULL DEFAULT '{}',
  jurisdictions    TEXT[] NOT NULL DEFAULT '{}',
  business_unit_id UUID,
  priority         INT NOT NULL DEFAULT 0,
  requires_disclosure BOOLEAN NOT NULL DEFAULT false,
  effective_from   DATE NOT NULL,  -- an undated SOP gets its upload date, flagged as inferred
  effective_date_is_inferred BOOLEAN NOT NULL DEFAULT false,
  effective_to     DATE,
  review_by        DATE,
  superseded_by    UUID,
  UNIQUE (rule_id, tenant_id),
  FOREIGN KEY (chunk_id, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id),
  FOREIGN KEY (business_unit_id, tenant_id) REFERENCES business_units (business_unit_id, tenant_id),
  FOREIGN KEY (superseded_by, tenant_id) REFERENCES sop_rules (rule_id, tenant_id),
  CHECK (tenant_id <> 'GLOBAL')
);
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE sop_rules CASCADE"))
