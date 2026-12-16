"""a person may switch a source from the pattern path to the page reader, with who and when (ADR 0057)

One concern: the per-source switch P6 needs. The reader's gate opens only on a document the pattern path
drafts no row for (ADR 0052); a switched source gets no pattern drafts, so its next re-baseline is read
by the reader and a re-enrich then retires the pattern rows. The switch is a record, not a flag: who and
when are both required by a CHECK, and a source that is not switched carries neither. Undo clears both.
"""

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry "
            "ADD COLUMN reader_switched_at TIMESTAMPTZ, ADD COLUMN reader_switched_by TEXT, "
            "ADD CONSTRAINT sources_reader_switch CHECK ("
            "(reader_switched_at IS NULL AND reader_switched_by IS NULL) "
            "OR (reader_switched_at IS NOT NULL AND reader_switched_by IS NOT NULL "
            "AND btrim(reader_switched_by) <> ''))"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry DROP CONSTRAINT sources_reader_switch, "
            "DROP COLUMN reader_switched_at, DROP COLUMN reader_switched_by"
        )
    )
