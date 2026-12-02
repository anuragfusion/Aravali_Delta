"""ingest roles may update only the ledger and document columns the delta engine changes

Invariant 5: chunks are superseded, never overwritten. A table-level UPDATE let a bug rewrite
`text` or `chunk_hash` in place. The ingest roles now hold UPDATE on the bookkeeping columns only
(seen-at, absence counters, staleness, state, supersession). The service role keeps full rights:
tenant offboarding is the one audited erase (docs/02, "Non-negotiable constraints" 3).
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

LEDGER_COLS = (
    "last_seen_document_id, last_seen_at, pending_retire_count, first_absent_at, "
    "absent_parser_version, absent_normaliser_version, is_stale, state, retired_at, superseded_by"
)
ROLES = "aravali_tenant, aravali_global"


def upgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ON chunk_ledger, documents FROM {ROLES}"))
    op.execute(sa.text(f"GRANT UPDATE ({LEDGER_COLS}) ON chunk_ledger TO {ROLES}"))
    op.execute(sa.text(f"GRANT UPDATE (superseded_by) ON documents TO {ROLES}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ON chunk_ledger, documents FROM {ROLES}"))
    op.execute(sa.text(f"GRANT UPDATE ON chunk_ledger, documents TO {ROLES}"))
