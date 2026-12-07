"""no application role can UPDATE an authority-bearing table (invariants 5 and 19)

One concern: `appetite_rows`, `carrier_jurisdiction_status`, `underwriting_predicates` and
`sop_rules` carry what a carrier will write and what an agency decided. Migration 0015 already stops
a row from going live on an unconfirmed chunk, but a role holding UPDATE could still change a
CONFIRMED row's content (declined -> target) after a human reviewed it. A fact is superseded by a
new row, never edited.

WHY THE REVOKE IS WHOLE and not column-level: today nothing in the application updates these tables
(the only UPDATE is the owner-run `review_confirm_chunk`, 0024). There is no writer to grant.

WHEN A WRITER ARRIVES, GRANT A COLUMN, NEVER THE TABLE. Examples, each when its code exists:
  GRANT UPDATE (effective_to) ON carrier_jurisdiction_status TO aravali_global;  -- withdrawal
  GRANT UPDATE (valid_to)     ON appetite_rows               TO aravali_global;
  GRANT UPDATE (superseded_by) ON sop_rules                  TO aravali_tenant;  -- an SOP supersedes
Never `state`, `source_confirmed`, `authority_type` or `authority_rank`. Do not restore the old
table-level grant because "it used to be there": that silently undoes this migration.

Insert stays: the D2 producer runs in the tenant worker (core/hashing/apply.py). The request role
(aravali_api) has only SELECT on these tables already (0012).
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

TABLES = "appetite_rows, carrier_jurisdiction_status, underwriting_predicates, sop_rules"
ROLES = "aravali_tenant, aravali_global"


def upgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ON {TABLES} FROM {ROLES}"))


def downgrade() -> None:
    op.execute(sa.text(f"GRANT UPDATE ON {TABLES} TO {ROLES}"))
