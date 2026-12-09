"""a document records what the chunker read in it and how many appetite rows it yielded (ADR 0048)

One concern: what a document's reading produced, so a reading that produced nothing is a number and not
a silence.
- `shapes`: per page, the shape a reader matched (`matrix`, `class_list`) or `none`:
  `[{"page": 2, "shape": "matrix", "reader": "matrix"}]`. NULL is "written before the record existed",
  never `none` (invariant 17). `prose` is not a detected shape: it is what the chunker emits when it
  understood nothing, so only a person declares it (0037).
- `row_count`: the appetite rows the document's reading drafted, so a later revision is compared with it
  (`rows_dropped`; a document that had rows and reads none halts, `rows_vanished`). NULL is unknown.
- A re-baseline re-reads the same bytes and keeps the same document row (0030): the ingest roles may
  update these two columns and, as before, no others.
"""

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

ROLES = "aravali_tenant, aravali_global"


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE documents ADD COLUMN shapes JSONB, "
            "ADD COLUMN row_count INTEGER CHECK (row_count >= 0)"
        )
    )
    op.execute(sa.text(f"GRANT UPDATE (shapes, row_count) ON documents TO {ROLES}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE (shapes, row_count) ON documents FROM {ROLES}"))
    op.execute(sa.text("ALTER TABLE documents DROP COLUMN shapes, DROP COLUMN row_count"))
