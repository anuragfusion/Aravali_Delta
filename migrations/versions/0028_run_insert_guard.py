"""a run is never inserted already reviewed, and a release run only releases an approved halt

One concern: what an INSERT into ingestion_runs may carry (invariant 3). 0026 limited who may UPDATE
the review columns; `aravali_api`, `aravali_tenant` and `aravali_global` keep table-level INSERT
(0012: the G2d trigger endpoint and the workers need it), so a row could be born decided, and a
release run could point at a run nobody approved. Both are invalid states, so they are refused in the
schema, not by grants: a grant says who writes, not what may be written.

A row CHECK cannot do either: one needs insert vs update, the other a lookup of another row. Hence a
BEFORE INSERT trigger. It is NOT SECURITY DEFINER: the lookup runs under the inserting role's row
security, so a tenant role cannot probe another tenant's runs through it. The tenant match itself
stays with the composite foreign key from 0027. A retry of a failed release revives the same release
row by UPDATE (core/release.py), so neither this trigger nor `ingestion_runs_one_release` blocks it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

FUNCTION = """
CREATE FUNCTION ingestion_runs_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.review_decision IS NOT NULL OR NEW.reviewed_by IS NOT NULL OR NEW.reviewed_at IS NOT NULL
  THEN
    RAISE EXCEPTION 'a run is never inserted already reviewed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.mode = 'release' AND NEW.release_of IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM ingestion_runs h
       WHERE h.run_id = NEW.release_of AND h.outcome = 'halted' AND h.mode <> 'release'
         AND h.review_decision = 'approved')
  THEN
    RAISE EXCEPTION 'a release run must point at an approved halted run'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.execute(sa.text(FUNCTION))
    op.execute(
        sa.text(
            "CREATE TRIGGER ingestion_runs_insert_guard BEFORE INSERT ON ingestion_runs "
            "FOR EACH ROW EXECUTE FUNCTION ingestion_runs_insert_guard()"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER ingestion_runs_insert_guard ON ingestion_runs"))
    op.execute(sa.text("DROP FUNCTION ingestion_runs_insert_guard()"))
