"""ingestion_runs.reader_version and reader_counts: what the page reader did on a run (ADR 0052)

One concern: the reader on the run's own record. `reader_version` is the version the run's reader rows
were derived under (ADR 0051), compared like the parser and normaliser versions (invariant 3): a release
under another one is drift, and a re-baseline may run when only it changed. `reader_counts` holds
pages_unread, rows_verified, rows_written and rows_no_code, which the batch signals read.

Both NULL together: the gate did not open (the reader did not run), or the run is from before 0044.
NULL is never read as "no reader rows" (invariant 17). Written only when a run finishes: column UPDATE
for the workers, no INSERT grant, as for 0032.
"""

import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

WORKERS = "aravali_tenant, aravali_global"
COLUMNS = "reader_version, reader_counts"


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "ADD COLUMN reader_version TEXT CHECK (btrim(reader_version) <> ''), "
            "ADD COLUMN reader_counts JSONB CHECK (jsonb_typeof(reader_counts) = 'object'), "
            "ADD CONSTRAINT ingestion_runs_reader_together CHECK ("
            "(reader_version IS NULL) = (reader_counts IS NULL))"
        )
    )
    op.execute(sa.text(f"GRANT UPDATE ({COLUMNS}) ON ingestion_runs TO {WORKERS}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ({COLUMNS}) ON ingestion_runs FROM {WORKERS}"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_reader_together, "
            "DROP COLUMN reader_counts, DROP COLUMN reader_version"
        )
    )
