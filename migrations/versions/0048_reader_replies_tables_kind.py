"""reader_replies and reader_reply_discards accept a third reader, 'tables' (ADR 0058, T4)

One concern: the `reader` CHECK on both tables listed only 'sections' and 'legend', so a stored tables
half (ADR 0058 D4: its own reader_version key) and its logged discard were refused. Nothing else changes:
no grant, no policy, no column. Downgrade refuses if any 'tables' row exists (the CHECK would fail),
which is right: a stored reply is never deleted to make a downgrade pass.
"""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

TABLES = ("reader_replies", "reader_reply_discards")


def _set(readers: str) -> None:
    for t in TABLES:
        op.execute(sa.text(f"ALTER TABLE {t} DROP CONSTRAINT {t}_reader_check"))
        op.execute(
            sa.text(
                f"ALTER TABLE {t} ADD CONSTRAINT {t}_reader_check CHECK (reader IN ({readers}))"
            )
        )


def upgrade() -> None:
    _set("'sections','legend','tables'")


def downgrade() -> None:
    _set("'sections','legend'")
