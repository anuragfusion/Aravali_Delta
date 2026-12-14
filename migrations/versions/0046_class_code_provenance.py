"""class_codes provenance: where a seeded code came from and when it was fetched

`class_codes` is reference data and was created with no provenance columns. NAICS and SIC are seeded
from public-domain lists (Census, SEC); each row now says which list, its URL and the fetch date, so
a code can be traced to its source (CLAUDE.md section 7, step 1). All three are nullable: a code with
no recorded source (a later NCCI or ISO row) says so by being NULL, never by a guessed value.
"""

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE class_codes
  ADD COLUMN source     TEXT,
  ADD COLUMN source_url TEXT,
  ADD COLUMN fetched_at DATE
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE class_codes DROP COLUMN source, DROP COLUMN source_url, DROP COLUMN fetched_at"
        )
    )
