"""ontology: concepts and concept_edges

A graph in Postgres, not a taxonomy and not Neo4j (ADR 0007). Empty until Phase D.
Expansion follows synonym_of and narrower_than only, 2 hops, confidence >= 0.60, recall only.
excludes edges are never used to expand and are never auto-promoted.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE concepts (
  concept_id     UUID PRIMARY KEY,
  canonical_name TEXT NOT NULL,
  kind           TEXT NOT NULL CHECK (kind IN ('class','peril','coverage','industry','term')),
  external_refs  JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE concept_edges (
  edge_id          UUID PRIMARY KEY,
  from_id          UUID NOT NULL REFERENCES concepts (concept_id),
  to_id            UUID NOT NULL REFERENCES concepts (concept_id),
  relation         TEXT NOT NULL CHECK (relation IN
                     ('narrower_than','synonym_of','related_to','excludes','typically_requires')),
  confidence       NUMERIC(3,2) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  source           TEXT NOT NULL,
  direction_matters BOOLEAN NOT NULL DEFAULT false,
  CHECK (from_id <> to_id)
);
CREATE INDEX concept_edges_from ON concept_edges (from_id, relation);
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE concept_edges, concepts CASCADE"))
