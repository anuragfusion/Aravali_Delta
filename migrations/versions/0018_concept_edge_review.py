"""ontology edges carry a review status; only a human path can set `curated` (invariant 8)

`excludes` edges must never be auto-promoted. Edges are now born `proposed`. `curated` needs a
named reviewer and a time (CHECK), and the ontology writer role (aravali_global) can neither
insert nor update the status or review columns, so no ingest or enrichment code can promote an
edge. Promotion is a service-role act through a reviewer path that does not exist yet.
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE concept_edges
  ADD COLUMN status TEXT NOT NULL DEFAULT 'proposed'
    CHECK (status IN ('proposed','curated','rejected')),
  ADD COLUMN reviewed_by TEXT,
  ADD COLUMN reviewed_at TIMESTAMPTZ,
  ADD CONSTRAINT concept_edge_review_pair CHECK ((reviewed_by IS NULL) = (reviewed_at IS NULL)),
  ADD CONSTRAINT concept_edge_curated_needs_reviewer
    CHECK (status = 'proposed' OR reviewed_by IS NOT NULL);
REVOKE INSERT, UPDATE ON concept_edges FROM aravali_global;
GRANT INSERT (edge_id, from_id, to_id, relation, confidence, source, direction_matters)
  ON concept_edges TO aravali_global;
GRANT UPDATE (confidence, source, direction_matters) ON concept_edges TO aravali_global;
"""

DOWN = """
REVOKE INSERT, UPDATE ON concept_edges FROM aravali_global;
GRANT INSERT, UPDATE ON concept_edges TO aravali_global;
ALTER TABLE concept_edges DROP CONSTRAINT concept_edge_curated_needs_reviewer,
  DROP CONSTRAINT concept_edge_review_pair, DROP COLUMN reviewed_at, DROP COLUMN reviewed_by,
  DROP COLUMN status;
"""


def upgrade() -> None:
    for stmt in UP.strip().split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip().rstrip(";")))


def downgrade() -> None:
    for stmt in DOWN.strip().split(";\n"):
        if stmt.strip():
            op.execute(sa.text(stmt.strip().rstrip(";")))
