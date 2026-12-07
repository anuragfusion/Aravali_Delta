"""a release run points at the halted run it releases (invariant 3)

One concern: `mode = 'release'` and `release_of`. A reviewer's approval enqueues a new run that reads
the SAME stored bytes as the halted one and skips only the 30% halt; the engine's own rules (two
confirming crawls, a quarantined replacement never retires its predecessor, supersede not overwrite)
still apply. `release_of` ties the two, inside one tenant (the composite foreign key), and the unique
index allows ONE release run per halted run: the second guard against a double approve, after the
compare-and-set in 0026.

What the database does NOT check, and code and tests must: that the target is `halted`, and that it
is not itself a release run.

0020 said no table references `ingestion_runs`. The self-reference makes that false. Offboarding
deletes a tenant's runs in ONE statement, and a NO ACTION foreign key is checked at the end of the
statement, so a halted run and its release run go together; the offboarding test seeds such a pair.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_mode_check"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs ADD CONSTRAINT ingestion_runs_mode_check "
            "CHECK (mode IN ('normal','rebaseline','release'))"
        )
    )
    op.execute(sa.text("ALTER TABLE ingestion_runs ADD COLUMN release_of UUID"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "ADD CONSTRAINT ingestion_runs_release_of_fk "
            "FOREIGN KEY (release_of, tenant_id) REFERENCES ingestion_runs (run_id, tenant_id), "
            "ADD CONSTRAINT ingestion_runs_release_pair "
            "CHECK ((mode = 'release') = (release_of IS NOT NULL))"
        )
    )
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX ingestion_runs_one_release ON ingestion_runs (release_of) "
            "WHERE release_of IS NOT NULL"
        )
    )


def downgrade() -> None:
    # Row security is FORCED (0011): the owner would delete nothing silently. Same sequence as 0020.
    op.execute(sa.text("ALTER TABLE ingestion_runs NO FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("DELETE FROM ingestion_runs WHERE mode = 'release'"))
    op.execute(sa.text("ALTER TABLE ingestion_runs FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("DROP INDEX ingestion_runs_one_release"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "DROP CONSTRAINT ingestion_runs_release_pair, "
            "DROP CONSTRAINT ingestion_runs_release_of_fk"
        )
    )
    op.execute(sa.text("ALTER TABLE ingestion_runs DROP COLUMN release_of"))
    op.execute(sa.text("ALTER TABLE ingestion_runs DROP CONSTRAINT ingestion_runs_mode_check"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs ADD CONSTRAINT ingestion_runs_mode_check "
            "CHECK (mode IN ('normal','rebaseline'))"
        )
    )
