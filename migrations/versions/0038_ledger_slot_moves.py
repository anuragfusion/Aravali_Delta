"""ingest roles may move a live chunk's slot_key in place (ADR 0049)

One concern: a chunk matched by hash whose occurrence slot moved (a new chunk came first under its
heading) keeps its row and takes its new slot, so the new chunk is not inserted on top of it. Only
slot_key: text, chunk_hash and every other content column stay ungranted (invariant 5).
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

ROLES = "aravali_tenant, aravali_global"


def upgrade() -> None:
    op.execute(sa.text(f"GRANT UPDATE (slot_key) ON chunk_ledger TO {ROLES}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE (slot_key) ON chunk_ledger FROM {ROLES}"))
