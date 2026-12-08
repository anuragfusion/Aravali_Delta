"""carriers.aliases: other names a carrier is known by (owner ruling 2026-12-08: PHLY)

One concern: a carrier's aliases. "Philadelphia Insurance (PHLY)" is not a name: the carrier is
`Philadelphia Insurance Companies`, and PHLY an alias. No aliases is NULL, never an empty array.
Written by `make seed` (owner role) from seeds/carriers.csv; no app role writes it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE carriers ADD COLUMN aliases TEXT[] CHECK (cardinality(aliases) > 0)")
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE carriers DROP COLUMN aliases"))
