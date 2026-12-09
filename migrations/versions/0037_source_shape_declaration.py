"""a person may declare a source prose, with who looked, what they saw and when (ADR 0048)

One concern: the one escape hatch from the `no_rows` flag. Only 'prose' can be declared. Every other
shape is detected, never declared, because a declaration would hide a detection failure. A declaration
is a record, not a flag: a note (what was seen), who, and when are all required by a CHECK, and an
undeclared source carries none of them. The ops view counts the declared sources: every escape hatch is
counted.
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry "
            "ADD COLUMN expected_shape TEXT, ADD COLUMN expected_shape_note TEXT, "
            "ADD COLUMN expected_shape_by TEXT, ADD COLUMN expected_shape_at TIMESTAMPTZ, "
            "ADD CONSTRAINT sources_shape_declaration CHECK ("
            "(expected_shape IS NULL AND expected_shape_note IS NULL "
            "AND expected_shape_by IS NULL AND expected_shape_at IS NULL) "
            "OR (expected_shape = 'prose' AND btrim(expected_shape_note) <> '' "
            "AND btrim(expected_shape_by) <> '' AND expected_shape_at IS NOT NULL))"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE sources_registry DROP CONSTRAINT sources_shape_declaration, "
            "DROP COLUMN expected_shape, DROP COLUMN expected_shape_note, "
            "DROP COLUMN expected_shape_by, DROP COLUMN expected_shape_at"
        )
    )
