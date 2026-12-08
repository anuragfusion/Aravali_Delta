"""what a run did, on the run's own record (ADR 0044): chunks inserted, retired, leftovers superseded

One concern: the counts of a finished run. The batch runner stopped on counts it inferred from
ledger timestamps inside the run's window; that was a guess about our own writes, and it broke in a
test whose clock was not the database's. The run now records them.

- `chunks_inserted`: every chunk row the run inserted.
- `chunks_retired`: rows that were LIVE and the run retired. What the runner's guard stops on.
- `leftovers_superseded`: quarantined rows no reading makes any more, superseded by their slot's live
  chunk. Not a change to any answer, so not in the guard; recorded so the record says what happened.

All three or none (`ingestion_runs_counts_together`). NULL is a run from before 0032 or one that
ended in error (it stored nothing it could count): never read as 0. A noop or halted run records 0.
No backfill: rebuilding old counts from timestamps is the guess this replaces.

Worker UPDATE on ingestion_runs is column-level since 0026, so the columns are granted. They are
written only when a run finishes, never on insert: no INSERT grant.
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

WORKERS = "aravali_tenant, aravali_global"
COLUMNS = "chunks_inserted, chunks_retired, leftovers_superseded"


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "ADD COLUMN chunks_inserted INT CHECK (chunks_inserted >= 0), "
            "ADD COLUMN chunks_retired INT CHECK (chunks_retired >= 0), "
            "ADD COLUMN leftovers_superseded INT CHECK (leftovers_superseded >= 0), "
            "ADD CONSTRAINT ingestion_runs_counts_together CHECK ("
            "(chunks_inserted IS NULL) = (chunks_retired IS NULL) "
            "AND (chunks_inserted IS NULL) = (leftovers_superseded IS NULL))"
        )
    )
    op.execute(sa.text(f"GRANT UPDATE ({COLUMNS}) ON ingestion_runs TO {WORKERS}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ({COLUMNS}) ON ingestion_runs FROM {WORKERS}"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_counts_together, "
            "DROP COLUMN leftovers_superseded, DROP COLUMN chunks_retired, "
            "DROP COLUMN chunks_inserted"
        )
    )
