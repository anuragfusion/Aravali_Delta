"""appetite_rows can hold a row whose state is not known, and names its class by label (ADR 0027)

The five general guides name no state. With `jurisdiction_code NOT NULL` they could produce no rows,
or a row per state that nobody stated (invariant 2 forbids that). So:

  - `jurisdiction_code` becomes nullable and `jurisdiction_mode` says why: 'explicit_inclusion' (a
    state is named) or 'unknown' / 'varies_unspecified' (none is, and none is ever filled in);
  - a CHECK ties the two together, so an unknown mode cannot carry a state and an explicit one must;
  - `class_label` holds the class as the guide prints it. The guides give names, not codes, and no
    crosswalk to a code system is verified, so `class_code` stays NULL; a row must have one of them.

The table is empty (its producer is Phase D2), so the new NOT NULL column needs no backfill; the
temporary default is dropped in the same migration.
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# VERIFY: class_code can still be set with no class_system, and no code crosswalk is verified (docs/verify.md)
UP = """
ALTER TABLE appetite_rows ALTER COLUMN jurisdiction_code DROP NOT NULL;
ALTER TABLE appetite_rows ADD COLUMN jurisdiction_mode TEXT NOT NULL DEFAULT 'explicit_inclusion'
  CONSTRAINT appetite_rows_mode_values
  CHECK (jurisdiction_mode IN ('explicit_inclusion','varies_unspecified','unknown'));
ALTER TABLE appetite_rows ALTER COLUMN jurisdiction_mode DROP DEFAULT;
ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_scope_matches_mode CHECK (
  (jurisdiction_mode = 'explicit_inclusion' AND jurisdiction_code IS NOT NULL)
  OR (jurisdiction_mode IN ('varies_unspecified','unknown') AND jurisdiction_code IS NULL));
ALTER TABLE appetite_rows ADD COLUMN class_label TEXT
  CONSTRAINT appetite_rows_label_present CHECK (class_label IS NULL OR btrim(class_label) <> '');
ALTER TABLE appetite_rows ADD CONSTRAINT appetite_rows_names_a_class
  CHECK (class_label IS NOT NULL OR class_code IS NOT NULL);
"""

DOWN = """
ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_names_a_class;
ALTER TABLE appetite_rows DROP COLUMN class_label;
ALTER TABLE appetite_rows DROP CONSTRAINT appetite_rows_scope_matches_mode;
ALTER TABLE appetite_rows DROP COLUMN jurisdiction_mode;
ALTER TABLE appetite_rows ALTER COLUMN jurisdiction_code SET NOT NULL;
"""


def upgrade() -> None:
    for stmt in UP.strip().split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip().rstrip(";")))


def downgrade() -> None:
    for stmt in DOWN.strip().split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip().rstrip(";")))
