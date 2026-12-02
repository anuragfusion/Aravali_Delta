"""reference data: jurisdictions, line rules, lines of business, class codes

No values are stated here. private_market and every filing regime ship NULL (docs/verify.md).
There is no private_market column on jurisdictions: the concept is per line.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE jurisdictions (
  code           TEXT PRIMARY KEY CHECK (code ~ '^(US|CA)-[A-Z]{2}$'),
  country        CHAR(2) NOT NULL CHECK (country IN ('US','CA')),
  name           TEXT NOT NULL,
  kind           TEXT NOT NULL CHECK (kind IN ('state','province','territory','district')),
  regulator_name TEXT,
  CHECK (left(code, 2) = country)
);

-- Taxonomy is not specified yet (docs audit G10): the table exists, empty, until it is decided.
CREATE TABLE lines_of_business (
  lob_code    TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  parent_code TEXT REFERENCES lines_of_business (lob_code)
);

CREATE TABLE jurisdiction_line_rules (
  jurisdiction_code        TEXT NOT NULL REFERENCES jurisdictions (code),
  lob_code                 TEXT NOT NULL REFERENCES lines_of_business (lob_code),
  private_market           BOOLEAN,  -- NULL = nobody has verified it. NEVER read NULL as false.
  filing_regime            TEXT CHECK (filing_regime IN
                             ('prior_approval','file_and_use','use_and_file','flex_rating','no_file')),
  surplus_lines_allowed    BOOLEAN,
  diligent_search_required BOOLEAN,
  export_list_exists       BOOLEAN,
  notes                    TEXT,
  PRIMARY KEY (jurisdiction_code, lob_code)
);

CREATE TABLE class_codes (
  class_code_id     UUID PRIMARY KEY,
  system            TEXT NOT NULL CHECK (system IN ('NAICS','SIC','NCCI','ISO_GL','state_wc')),
  code              TEXT NOT NULL,
  system_version    TEXT,
  description       TEXT,
  jurisdiction_code TEXT REFERENCES jurisdictions (code),
  effective_from    DATE,
  effective_to      DATE
);
-- (system, code) alone cannot hold one code in two states or two versions.
CREATE UNIQUE INDEX class_codes_identity ON class_codes
  (system, code, COALESCE(jurisdiction_code, ''), COALESCE(system_version, ''),
   COALESCE(effective_from, DATE '0001-01-01'));
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP TABLE class_codes, jurisdiction_line_rules, lines_of_business, jurisdictions CASCADE"
        )
    )
