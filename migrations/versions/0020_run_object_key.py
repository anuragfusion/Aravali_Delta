"""a run records where its bytes are: ingestion_runs.source_object_key (ADR 0021)

The job payload is a run id and nothing else (docs/13), so the run row must say where the document
is. A fixed key convention is enforced nowhere and would force every stored document to be copied
under a new name when a parser bump re-ingests it (those bytes already sit at documents.storage_key).

The column is NOT NULL with no default and no sentinel: a placeholder would sit in a constraint that
says every run has bytes. Existing rows are the noop probe job's and the tests': no ingestion
history. They are deleted EXPLICITLY. No table references ingestion_runs; if one did, the DELETE would
fail rather than cascade. Row security is FORCED on this table (0011), so the owner would delete
nothing silently; it is switched off for the DELETE and back on in the same transaction.
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE ingestion_runs NO FORCE ROW LEVEL SECURITY"))
    op.execute(sa.text("DELETE FROM ingestion_runs"))
    op.execute(sa.text("ALTER TABLE ingestion_runs FORCE ROW LEVEL SECURITY"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs ADD COLUMN source_object_key TEXT NOT NULL "
            "CONSTRAINT ingestion_runs_object_key_present CHECK (btrim(source_object_key) <> '')"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE ingestion_runs DROP COLUMN source_object_key"))
