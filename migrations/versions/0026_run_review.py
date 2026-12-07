"""who decided a halted run, and when (invariant 3: a halted run is released by a person)

One concern: the review of a halted ingestion run. `reviewed_by`, `reviewed_at` and
`review_decision` say who approved or rejected it. The three move together (a decision with no
reviewer is not stored) and only a `halted` run can carry one. Single use is a compare-and-set in
code (`... WHERE review_decision IS NULL AND outcome = 'halted'`): 0 rows updated means it was
already decided. The reviewer's note is not a column; it goes into `audit_log.detail`.

WHY THE GRANTS CHANGE: `aravali_tenant` and `aravali_global` held table-level UPDATE on
`ingestion_runs` (0012), so a worker could have set `review_decision` itself, which defeats a gate
that exists to put a person between a halt and its release. Same pattern as 0025: revoke the table,
grant columns. The columns granted are exactly what the workers update today
(`core/db/repositories/runs.py`: touch_run_result, touch_run_error, the outcome update).
`aravali_service` keeps its table-level UPDATE and is the only role that can UPDATE the review
columns. That is NOT a guarantee that only it sets them: `aravali_api`, `aravali_tenant` and
`aravali_global` keep table-level INSERT (0012), so a row could be INSERTED already decided. What
stops that is in the schema, not here: 0028.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

WORKERS = "aravali_tenant, aravali_global"
WORKER_COLUMNS = (
    "outcome, finished_at, source_id, parser_version, normaliser_version, halt_reason, proposed_diff"
)


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "ADD COLUMN reviewed_by TEXT, "
            "ADD COLUMN reviewed_at TIMESTAMPTZ, "
            "ADD COLUMN review_decision TEXT CHECK (review_decision IN ('approved','rejected'))"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "ADD CONSTRAINT ingestion_runs_review_complete CHECK ("
            "(reviewed_by IS NULL) = (review_decision IS NULL) "
            "AND (reviewed_at IS NULL) = (review_decision IS NULL)), "
            "ADD CONSTRAINT ingestion_runs_review_only_halted CHECK ("
            "review_decision IS NULL OR outcome = 'halted')"
        )
    )
    op.execute(sa.text(f"REVOKE UPDATE ON ingestion_runs FROM {WORKERS}"))
    op.execute(sa.text(f"GRANT UPDATE ({WORKER_COLUMNS}) ON ingestion_runs TO {WORKERS}"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE UPDATE ({WORKER_COLUMNS}) ON ingestion_runs FROM {WORKERS}"))
    op.execute(sa.text(f"GRANT UPDATE ON ingestion_runs TO {WORKERS}"))
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "DROP CONSTRAINT ingestion_runs_review_only_halted, "
            "DROP CONSTRAINT ingestion_runs_review_complete"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE ingestion_runs "
            "DROP COLUMN review_decision, DROP COLUMN reviewed_at, DROP COLUMN reviewed_by"
        )
    )
