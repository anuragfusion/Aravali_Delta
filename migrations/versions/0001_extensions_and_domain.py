"""extensions and the tenant_id domain

The tenant_id domain is NOT NULL, has no default, and carries the shape CHECK, so every tenant_id
column in the schema has all three by construction (docs/02 constraint 1). The pattern is anchored:
an id can never contain ':' or '*' and corrupt the Redis key namespace or the offboarding glob.
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UP = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE DOMAIN tenant_id_t AS TEXT NOT NULL
  CHECK (VALUE = 'GLOBAL' OR VALUE ~ '^agy_[a-z0-9]+$');
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP DOMAIN tenant_id_t"))
