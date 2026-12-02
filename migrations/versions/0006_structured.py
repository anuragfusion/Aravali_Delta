"""structured path: carrier_jurisdiction_status, appetite_rows, underwriting_predicates

authority_type is narrowed to the two FACT levels. agency_sop is a recommendation, never an
underwriting fact, and must not be representable on a fact table (ADR 0010, C1).
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

FACT_AUTH = """
  authority_type TEXT NOT NULL CHECK (authority_type IN ('carrier_to_agency','carrier_published')),
  authority_rank SMALLINT NOT NULL,
  CHECK ((authority_type, authority_rank) IN (('carrier_to_agency',50),('carrier_published',10))),
  CHECK ((tenant_id = 'GLOBAL') = (authority_type = 'carrier_published'))"""

UP = f"""
CREATE TABLE carrier_jurisdiction_status (
  status_id         UUID PRIMARY KEY,
  tenant_id         tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  carrier_id        UUID NOT NULL REFERENCES carriers (carrier_id),
  jurisdiction_code TEXT NOT NULL REFERENCES jurisdictions (code),
  lob_code          TEXT NOT NULL REFERENCES lines_of_business (lob_code),
  status            TEXT NOT NULL CHECK (status IN ('active','restricted','withdrawn','not_filed','unknown')),
  admitted          BOOLEAN,  -- NULL = unknown, never false
  effective_from    DATE,
  effective_to      DATE,
  source_chunk_id   UUID NOT NULL,
  confidence        NUMERIC(3,2) CHECK (confidence BETWEEN 0 AND 1),
  {FACT_AUTH},
  provenance        JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  FOREIGN KEY (source_chunk_id, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id)
);
CREATE INDEX cjs_lookup ON carrier_jurisdiction_status (carrier_id, jurisdiction_code, lob_code);

CREATE TABLE appetite_rows (
  appetite_row_id   UUID PRIMARY KEY,
  tenant_id         tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  carrier_id        UUID NOT NULL REFERENCES carriers (carrier_id),
  program_id        UUID REFERENCES carrier_programs (program_id),
  lob_code          TEXT NOT NULL REFERENCES lines_of_business (lob_code),
  class_system      TEXT CHECK (class_system IN ('NAICS','SIC','NCCI','ISO_GL','state_wc')),
  class_code        TEXT,
  jurisdiction_code TEXT NOT NULL REFERENCES jurisdictions (code),
  appetite          TEXT NOT NULL CHECK (appetite IN ('target','acceptable','restricted','declined','unknown')),
  revenue_min       NUMERIC(14,2),
  revenue_max       NUMERIC(14,2),
  tiv_min           NUMERIC(14,2),
  tiv_max           NUMERIC(14,2),
  band_currency     CHAR(3),
  source_chunk_id   UUID NOT NULL,
  confidence        NUMERIC(3,2) CHECK (confidence BETWEEN 0 AND 1),
  valid_from        DATE,
  valid_to          DATE,
  effective_date    DATE,
  effective_date_is_inferred BOOLEAN NOT NULL DEFAULT false,
  page_start        INT,
  {FACT_AUTH},
  provenance        JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  UNIQUE (appetite_row_id, tenant_id),
  FOREIGN KEY (source_chunk_id, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id)
);
CREATE INDEX appetite_lookup ON appetite_rows (carrier_id, jurisdiction_code, lob_code, class_system, class_code);

CREATE TABLE underwriting_predicates (
  predicate_id    UUID PRIMARY KEY,
  tenant_id       tenant_id_t NOT NULL REFERENCES tenants (tenant_id),
  appetite_row_id UUID NOT NULL,
  kind            TEXT NOT NULL,
  operator        TEXT NOT NULL,
  value           TEXT NOT NULL,
  units           TEXT,
  source_chunk_id UUID NOT NULL,
  confidence      NUMERIC(3,2) CHECK (confidence BETWEEN 0 AND 1),
  FOREIGN KEY (appetite_row_id, tenant_id) REFERENCES appetite_rows (appetite_row_id, tenant_id),
  FOREIGN KEY (source_chunk_id, tenant_id) REFERENCES chunk_ledger (chunk_id, tenant_id)
);
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP TABLE underwriting_predicates, appetite_rows, carrier_jurisdiction_status CASCADE"
        )
    )
