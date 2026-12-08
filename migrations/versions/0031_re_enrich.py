"""re-enrich: which enrichment wrote a chunk, and when a failed one is tried again (ADR 0044)

One concern: re-deriving enrichment from bytes already stored.

- `chunk_ledger.enrichment_version`: the enrichment code that wrote the row. NULL is "written before
  versions were recorded": never read as current (invariant 17), so a re-enrich takes it up.
- `chunk_ledger.enrich_attempts`, `next_enrich_at`, `enrich_given_up_at`: the retry schedule of a chunk
  quarantined because enrichment failed. Given up means a person looks at it (the ops view).
- `ingestion_runs.enrichment_version`, and modes `re_enrich` and `enrich_retry`: a release applies what
  the reviewer saw, and an enrichment version is part of what they saw.

The ingest roles may write only these columns, as 0014 and 0015 limit the rest.
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

ROLES = "aravali_tenant, aravali_global"
MODES = "('normal','rebaseline','release','re_enrich','enrich_retry')"

UP = f"""
ALTER TABLE chunk_ledger
  ADD COLUMN enrichment_version TEXT,
  ADD COLUMN enrich_attempts INT NOT NULL DEFAULT 0 CHECK (enrich_attempts >= 0),
  ADD COLUMN next_enrich_at TIMESTAMPTZ,
  ADD COLUMN enrich_given_up_at TIMESTAMPTZ;
ALTER TABLE ingestion_runs ADD COLUMN enrichment_version TEXT;
ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_mode_check;
ALTER TABLE ingestion_runs ADD CONSTRAINT ingestion_runs_mode_check CHECK (mode IN {MODES});
GRANT INSERT (enrichment_version) ON chunk_ledger TO {ROLES};
GRANT UPDATE (enrichment_version, enrich_attempts, next_enrich_at, enrich_given_up_at)
  ON chunk_ledger TO {ROLES};
GRANT UPDATE (enrichment_version) ON ingestion_runs TO {ROLES};
"""

DOWN = f"""
REVOKE UPDATE (enrichment_version) ON ingestion_runs FROM {ROLES};
REVOKE UPDATE (enrichment_version, enrich_attempts, next_enrich_at, enrich_given_up_at)
  ON chunk_ledger FROM {ROLES};
REVOKE INSERT (enrichment_version) ON chunk_ledger FROM {ROLES};
DELETE FROM ingestion_runs WHERE mode IN ('re_enrich', 'enrich_retry');
ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_mode_check;
ALTER TABLE ingestion_runs ADD CONSTRAINT ingestion_runs_mode_check
  CHECK (mode IN ('normal','rebaseline','release'));
ALTER TABLE ingestion_runs DROP COLUMN enrichment_version;
ALTER TABLE chunk_ledger DROP COLUMN enrich_given_up_at, DROP COLUMN next_enrich_at,
  DROP COLUMN enrich_attempts, DROP COLUMN enrichment_version;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))
