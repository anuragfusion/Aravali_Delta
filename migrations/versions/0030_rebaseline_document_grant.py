"""a re-baseline may record what the re-read document can express (ADR 0040)

One concern: the ingest roles' column grant on `documents`. A re-baseline re-reads the SAME bytes, so it
keeps the same document row (a second live row with those bytes is refused by `documents_one_live_copy`,
0029) and only updates `can_express_decline`, which the new chunker may compute differently. Every other
document column stays out of reach of the ingest roles (0014).
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

ROLES = "aravali_tenant, aravali_global"


def upgrade() -> None:
    op.execute(sa.text(f"GRANT UPDATE (can_express_decline) ON documents TO {ROLES}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE (can_express_decline) ON documents FROM {ROLES}"))
